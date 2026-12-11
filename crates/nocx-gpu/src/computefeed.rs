//! `NOCX_COMPUTE_CPU_WAITS=1`: what goes to host queue
//! [`crate::queues::COMPUTE`] (fence waits, lists, signals) goes through one
//! thread of its own, in the order it was sent, and a wait is taken there on
//! the CPU: the queue is given the work behind it only once the fence has
//! reached the value, and never the wait itself.
//!
//! Why: both host queues are direct queues ([`crate::queues::COMPUTE_TYPE`]).
//! Under vkd3d-proton on RADV the graphics family has one Vulkan queue, so
//! both run on it, and the kernel runs what one Vulkan queue was given in
//! the order given. A compute submission waiting for the graphics queue
//! then holds back every graphics submission sent after it, though none of
//! them waits for anything. On the Vice City route this showed as 4.5 ms a
//! frame of the graphics queue "sent and not begun, no wait put on the
//! queue" (`NOCX_CARD_TIMES`, RX 9070 XT, RADV, Mesa 26.3).
//!
//! Waits put on the graphics queue for the compute queue's fence may now
//! come before that signal is sent. D3D12 allows a wait before its signal.
//! A real dependency cycle would hang here as it would on the card.
//!
//! Off by default.

use std::sync::OnceLock;
use std::sync::mpsc::{Receiver, Sender, channel};
use std::time::Duration;

use windows::Win32::Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0};
use windows::Win32::Graphics::Direct3D12::{ID3D12CommandList, ID3D12CommandQueue, ID3D12Fence};
use windows::Win32::System::Threading::{CreateEventW, WaitForSingleObject};

/// `NOCX_COMPUTE_CPU_WAITS`, read once.
pub(crate) fn on() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| {
        let on = std::env::var_os("NOCX_COMPUTE_CPU_WAITS").is_some_and(|v| v == "1");
        tracing::info!(on, "compute queue: waits taken on the CPU by a thread of its own (NOCX_COMPUTE_CPU_WAITS)");
        on
    })
}

enum Op {
    Wait(ID3D12Fence, u64),
    Lists(Vec<Option<ID3D12CommandList>>),
    Signal(ID3D12Fence, u64),
}

/// D3D12 queues, fences and closed lists may be used from any thread.
struct Sent(Op);
// SAFETY: see above; the thread only calls the queue and fence methods.
unsafe impl Send for Sent {}

struct Feed {
    sender: std::sync::Mutex<Sender<Sent>>,
}

static FEED: OnceLock<Feed> = OnceLock::new();

struct Queue(ID3D12CommandQueue);
// SAFETY: as for `Sent`.
unsafe impl Send for Queue {}

/// Starts the thread for `queue` (once; later calls keep the first).
pub(crate) fn start(queue: &ID3D12CommandQueue) {
    FEED.get_or_init(|| {
        let (sender, receiver) = channel::<Sent>();
        let queue = Queue(queue.clone());
        std::thread::Builder::new()
            .name("nocx: compute queue feed".into())
            .spawn(move || run(queue, receiver))
            .unwrap_or_else(|e| panic!("the compute queue's feed thread could not start: {e}"));
        Feed { sender: std::sync::Mutex::new(sender) }
    });
}

fn send(op: Op) {
    let Some(feed) = FEED.get() else {
        panic!("compute queue feed used before it was started");
    };
    let sender = feed.sender.lock().unwrap_or_else(|e| e.into_inner());
    if sender.send(Sent(op)).is_err() {
        panic!("the compute queue's feed thread is gone");
    }
}

pub(crate) fn wait(fence: &ID3D12Fence, value: u64) {
    send(Op::Wait(fence.clone(), value));
}

pub(crate) fn lists(lists: &[Option<ID3D12CommandList>]) {
    send(Op::Lists(lists.to_vec()));
}

pub(crate) fn signal(fence: &ID3D12Fence, value: u64) {
    send(Op::Signal(fence.clone(), value));
}

/// A wait longer than this is reported (and kept waiting).
const LONG: Duration = Duration::from_secs(2);

fn run(queue: Queue, receiver: Receiver<Sent>) {
    let queue = queue.0;
    // SAFETY: an auto-reset event with no name.
    let event = match unsafe { CreateEventW(None, false, false, None) } {
        Ok(event) => event,
        Err(e) => panic!("the compute queue's feed has no event ({e})"),
    };
    while let Ok(Sent(op)) = receiver.recv() {
        match op {
            Op::Wait(fence, value) => cpu_wait(&fence, value, event),
            Op::Lists(lists) => {
                // SAFETY: closed lists and our queue.
                unsafe { queue.ExecuteCommandLists(&lists) };
            }
            Op::Signal(fence, value) => {
                // SAFETY: our queue and a fence of ours.
                if let Err(e) = unsafe { queue.Signal(&fence, value) } {
                    tracing::error!(%e, value, "compute queue feed: a signal failed");
                }
            }
        }
    }
    // SAFETY: our event.
    let _ = unsafe { CloseHandle(event) };
}

fn cpu_wait(fence: &ID3D12Fence, value: u64, event: HANDLE) {
    // SAFETY: plain queries and our event.
    unsafe {
        if fence.GetCompletedValue() >= value {
            return;
        }
        if let Err(e) = fence.SetEventOnCompletion(value, event) {
            tracing::error!(%e, value, "compute queue feed: a wait could not be armed; going on without it");
            return;
        }
        // Only the event ends the wait: left set, it would end the next one early.
        let mut waited = Duration::ZERO;
        while WaitForSingleObject(event, LONG.as_millis() as u32) != WAIT_OBJECT_0 {
            waited += LONG;
            tracing::warn!(
                value,
                completed = fence.GetCompletedValue(),
                waited_s = waited.as_secs(),
                "compute queue feed: still waiting for a fence"
            );
        }
    }
}
