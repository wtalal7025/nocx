# Archived: linux/*.pre-jaxe

Moved here 2026-12-08.

Source: `linux/*.pre-jaxe` (tracked in git).

Reason: these are the launch scripts as they were BEFORE the jaxe -> Nocx
rename. Four of the five still carry the old `LARP_` / `larp_` prefix
(`common.sh.pre-jaxe`, `config.example.env.pre-jaxe`, `run.sh.pre-jaxe`,
`setup.sh.pre-jaxe`). Nothing in the tree references them: no script, no
Rust source, no build file and no doc greps for `pre-jaxe`.

They were being shipped to users inside the release archive, where they
could only confuse someone reading `linux/` or copying a stale script.

They are kept here for history. This code is not imported or executed.
