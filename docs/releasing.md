# Releasing

An authorized maintainer uses this procedure to publish the three archives from an accepted commit, verify the downloads and recover from failures.

The procedure follows the shared guidelines of [agent-workspace](https://github.com/shichirouji21/agent-workspace) at the commit `da19a68008c195a467c1102693582863cbfdd58f`: `guidelines/release-assets-guidelines.md`, `guidelines/readme-and-docs.md` and `guidelines/release-publication-guidelines.md`. `publish.py` writes that revision into each record.

You need Python 3.9 or later, `git` with your name and address configured, and [`gh`](https://cli.github.com/) signed in to github.com as someone who may write to the repository. [The packaging notes](../.github/scripts/release/README.md) explain how the archives are built and what the checks show.

`publish.py` records each step. Check the exit status of every command. Only 0 indicates success.

Before and after each write, the script checks the clone, the record and GitHub against the accepted state. It sends each write once to `https://api.github.com` for the recorded repository, regardless of the clone’s remotes or `gh` settings. Someone else can still change the repository between a check and a write. The check afterwards can only report that change.

Rules for the whole procedure:

- Every step that writes (`tag`, `draft`, `build`, `rerun`, `publish`, `verify`) needs its own authorization by the owner of the repository. Say with `--authorization` who gave it, when and for what, in place of `WHO, WHEN, WHAT` below; this goes into the record. A green run or a merged pull request is not an authorization.
- One person releases, with one record. Nobody else changes `main` from step 1 to the end of step 6. After that `main` may move, but it has to keep `.github/workflows/release-binaries.yml` while a check of step 7 is still to come: GitHub starts a workflow only while its file is on the default branch. Nobody else changes the tag or the release, or starts the release workflow, until the procedure is finished.
- Never move, overwrite, force or delete a tag, release or release file.
- The tag is public from step 2 on. The release and its files are public from step 6 on, and final.

These commands target v1.1.0. Check the [releases page](https://github.com/shichirouji21/nokori-meter/releases) for published versions. If the release is abandoned, correct the badge and install examples on `main` through review. Leave existing tags and assets untouched.

## Local file permissions

Keep the working directory and the release record private (mode `0700`). Choose an unused path inside a private directory and let `begin` create the record.

On macOS 26.5.1, the release script tests failed with `umask 077`. The test notices had mode `0600` instead of `0644`, and the test executables unpacked as `0700` instead of `0755`. The same checks passed with `umask 022`.

During publication and rehearsal, both `begin` and `tooling` run `selftest.py`. Keep the parentheses around those commands so the mask changes only in the subshell. To run the tests directly, use the same pattern.

```bash
(
  umask 022 &&
  python3 -B .github/scripts/release/selftest.py
)
```

## Prepare the release

Complete these checks in the pull request before starting step 1.

- `nokori-meter.cabal` has the new version. `CHANGELOG.md` begins with an empty `## Unreleased` and then the section `## X.Y.Z`, which becomes the release notes. The badge in `README.md`, the commands in [installation](installation.md) and the versions that the tests expect follow. This checks them:

  ```bash
  python3 .github/scripts/release/preflight.py source . ""
  ```

- The pull request has a green run of `Portable Release Assets`, which builds and checks the three archives of its head commit, and a green run of `CI`.
- The owner integrates exactly that commit: the tip of `main` becomes the accepted commit itself, by a fast-forward. The merge, squash and rebase buttons of GitHub can make another commit, for which there is no evidence. If a branch rule prevents the fast-forward, stop and ask the owner; do not work around it.

  ```bash
  git fetch origin
  git merge-base --is-ancestor origin/main "$COMMIT" && git push origin "${COMMIT}:refs/heads/main"
  ```

The handoff for the release names the values of step 1 and brings `approved.json`: the checksums of the programs that were tested, for each target. It is made from the file `collection.json` in the artifact `collection-N` of every run whose programs were tested and accepted:

```bash
python3 .github/scripts/release/identities.py approve collection-*.json > approved.json
```

## 1. Begin a record

Fill in the accepted commit, all 40 digits, and the number of its pull request:

```bash
COMMIT=ACCEPTED_COMMIT
PR=PULL_REQUEST_NUMBER
RECORD=$HOME/nokori-meter-release-v1.1.0
```

Work in a fresh clone. The record is a directory outside of it. Run this where `approved.json` is:

```bash
git clone https://github.com/shichirouji21/nokori-meter.git nokori-meter-release &&
  cd nokori-meter-release && git checkout --detach "$COMMIT"
```

```bash
(
  umask 022 &&
  python3 .github/scripts/release/publish.py begin --record "$RECORD" --repo shichirouji21/nokori-meter --tag v1.1.0 \
    --commit "$COMMIT" --pr "$PR" --approved ../approved.json
)
```

This tests the scripts, checks the versions and documented commands of the commit, and makes the record. It refuses when:

- the default branch is not `main`, or your login may not write;
- the pull request is not merged into `main`, or its head is not the commit;
- the tip of `main` is not the commit. A later tip, or a squashed commit with the same files, is another commit;
- the tag or a release for it exists. Then this is not a first attempt: [take stock](#take-stock).

## 2. Tag the commit

```bash
python3 .github/scripts/release/publish.py tag --record "$RECORD" --authorization "WHO, WHEN, WHAT"
```

This makes the annotated tag on GitHub in two writes: the tag object, which nobody sees yet, and then the tag that names it. It does not push from your clone. The tag carries the name and address that git has configured. If there are none, the step refuses; ask the owner instead of making them up.

## 3. Create the empty draft

```bash
python3 .github/scripts/release/publish.py draft --record "$RECORD" --authorization "WHO, WHEN, WHAT"
```

The notes are the version's section of the changelog; they are in `notes.md` in the record. The command prints the number of the draft.

## 4. Build, check and attach

```bash
python3 .github/scripts/release/publish.py build --record "$RECORD" --authorization "WHO, WHEN, WHAT" &&
  python3 .github/scripts/release/publish.py wait --record "$RECORD" &&
  python3 .github/scripts/release/publish.py keep --record "$RECORD"
```

`build` starts the workflow for this commit, these scripts and this draft, and prints the number of the run. Each run has a short value in its name that stands for its inputs, and the workflow refuses a value that does not fit them. `publish.py` knows a run by this value, never by being the newest. `wait` ends when the run has ended, and refuses when any of the seven jobs `preflight`, `draft`, `build` (three), `collect` and `attach` was not good. The three builds take most of the time.

`keep` puts the four files, the receipts and the evidence of the run into the record. The public release is measured against them, and GitHub deletes its copies after 90 days. It prints `SHA256SUMS` and the checksum of `SHA256SUMS` itself, which the summary of the run shows as well.

## 5. Inspect the draft

```bash
python3 .github/scripts/release/publish.py inspect --record "$RECORD"
```

This downloads the files of the draft and compares them with the kept ones. Then it compares the programs inside the archives with `approved.json`.

If a program is `UNKNOWN`, stop, leave the draft untouched and send the comparison to the owner. A change to the build machine can produce different bytes from the same commit. The new program needs assessment.

Compare the launcher, program and certificate hashes together for each target with one tested collection in the handoff. The script checks individual files. Stop if that combination has never been tested, even if each file is familiar on its own.

Show the owner the notes, the four files, the jobs, the comparison and the known [limits](limits.md), unless the publication was already authorized with them.

## 6. Publish

```bash
python3 .github/scripts/release/publish.py publish --latest --record "$RECORD" --authorization "WHO, WHEN, WHAT"
```

This inspects the draft once more and publishes it by its number, without changing anything else in it. Then it compares the public files, the notes and the latest release. `--latest` is for the newest stable version. For a correction of an older one use `--not-latest`. If the unpinned command selects a newer release, step 7 records `SUPERSEDED` for this one.

If the scripts were corrected in a file that a verification runs from the tag, `publish` refuses until the owner has [decided about that](#when-the-scripts-were-corrected).

## 7. Verify what is public

```bash
python3 .github/scripts/release/publish.py verify --record "$RECORD" --authorization "WHO, WHEN, WHAT" &&
  python3 .github/scripts/release/publish.py wait --record "$RECORD" &&
  python3 .github/scripts/release/publish.py verdict --record "$RECORD"
```

The run starts on the tag of the release. It does not matter where `main` is by then, or which release is the latest. On each of the three platforms the run installs the release by the commands of the README and the [installation guide](installation.md), without a login: by hand, with mise and a version, and with mise without a version. Nothing that was downloaded or installed runs before it was compared with the kept files. `verdict` takes only results that were made for this release, by a run on its tag and with the scripts that the record names. It downloads the public files once more from your machine.

By hand and with a version, a command installs this release or the check has failed. The command without a version installs what mise chooses, and has a state of its own:

| State | What was seen |
| --- | --- |
| `passed` | mise chose this release and installed what is in the kept archive |
| `pending` | mise holds this release back because it is too young. It says so, or it installs an older release without a word. The time when the limit ends is printed. |
| `superseded / not applicable` | mise chose a release with a higher version. This one will not be chosen again, so the state is final. It is not counted as passed. |
| `passed, not as written` | only in a rehearsal, which lifted the limit |
| failed | everything else, also an older release after the limit has ended. The run fails, and there is no verdict. |

A program that mise chose instead of this release is not run.

mise 2026.12.16 holds a release back for 24 hours by default. It does not report this value when nothing is set, so `pins.py` has it, with its source. That number is the default that mise documents, not a measurement of what it does. A value that mise reports counts instead, and when mise names another limit in a refusal, the check fails.

`verdict` ends in one of four ways:

- Exit status 0, `VERDICT: PASSED`: all three ways work as they are written on all three platforms.
- Exit status 3, `VERDICT: INCOMPLETE`: something is pending or did not run as written. Repeat step 7 after the printed time. **Expect this on the day of the publication**, because an earlier release is old enough and mise installs that one.
- Exit status 4, `VERDICT: SUPERSEDED`: by hand and with a version the release installs on all platforms, and a newer release has taken its place for the command without a version. This is final.
- Exit status 1: something is wrong. See [below](#after-the-publication). `wait` ends with it when the run failed, and there is no verdict then.

When the platforms differ, the first of these counts that one of them has: failed, incomplete, superseded, passed.

## 8. Finish

- While the verdict is `INCOMPLETE`, the release is published and its verification is not complete. After the printed time, do step 7 again, with a new authorization, from a clone at the commit that `status` shows as `tooling`. Do not lift the client's age limit for this; `publish.py` and the workflow refuse to do that for this repository.
- If the unpinned command selects a newer release, record `superseded / not applicable` with the observed version, date and reason. Verify the manual and pinned installs of this release either way.
- Report separately: implemented, integrated, tagged, published, verified. Name the runs and attempts, the checksums, the verdict of each platform, and what is still pending with its time and owner.
- Remove the clone. Keep the record.

## When a step fails

Check the remote state first. A write may have succeeded even if the command failed or received no response.

### Take stock

This only reads. It shows the record, the tag, the release with its files, and the last runs:

```bash
python3 .github/scripts/release/publish.py status --record "$RECORD"
```

When there is no record yet, name the repository and the tag instead:

```bash
python3 .github/scripts/release/publish.py status --repo shichirouji21/nokori-meter --tag v1.1.0
```

`check --record "$RECORD"` makes the comparison that comes before each write, and nothing else. It names the first thing that is not as it was accepted. After the publication it compares the clone, the record, the tag and the release with its notes and files. It asks neither where `main` is nor which release is the latest.

Anything that is there and is not from the record is a question for the owner. Do not begin a second record to get around a refusal.

### When nobody knows whether a write was done

`publish.py` saves in the record what it is about to write, before it sends it. If the answer is lost, or the program ends at that point, the write stays open. `status` shows it as `OPEN`, and all steps refuse until it is settled:

```bash
python3 .github/scripts/release/publish.py settle --record "$RECORD"
```

`settle` only reads. If GitHub has exactly what was to be written, it records that and closes the write. Go on with the next step. After the first of the two writes of `tag`, use `tag` again.

If GitHub does not have it, the write stays open. It may still arrive, and no waiting time rules that out. Use `settle` again later, or show the owner the output of `settle` and `status`. Only the owner can decide to give the write up:

```bash
python3 .github/scripts/release/publish.py abandon --record "$RECORD" --decision "WHO, WHEN, WHAT"
```

The record keeps what was given up, the decision and what GitHub showed. It does not repeat the write: that is a new step with its own authorization. From then on, the comparison before each write also looks for the abandoned one. If that has come after all, `publish.py` goes no further with this record. Stop and ask the owner.

One abandoned write is not looked for: the tag object, the first of the two writes of `tag`. Until a tag names it, it does not appear among the tags of the repository, and it changes nothing if it arrives late. The tag itself, `refs/tags/v1.1.0`, is looked for before each write.

When GitHub answers that it refuses a write (a status from 400 to 499, except 408), nothing was written and nothing stays open. Remove the cause and do the step again, if the authorization covers that.

### Before the publication

| What happened | What to do |
| --- | --- |
| A runner was lost, or a download host did not answer, and the log says so | Keep the log. With the owner's authorization use `rerun`, then `wait` and `keep`. It runs all jobs again, because archives of different attempts are not collected together. See first whether the host answers again. |
| A build or `collect` ends with `no address served` and a checksum | Each build and `collect` fetch the sources of the notices from raw.githubusercontent.com, hackage.haskell.org and downloads.haskell.org. `curl ended with` and a number means that the host did not answer: this is the case above. `it answered with other content` is not a failed download. Leave the draft unpublished and show the owner the address and the checksum. |
| GitHub limits requests (403 or 429, "rate limit") | Wait until the time that `gh api rate_limit` gives. If `status` shows no open write, use the same command again. |
| A test or a check failed | Do not run it again to get a pass. Leave the draft unpublished and report the failure with its evidence. |
| `attach` stopped part of the way | `status` lists what the draft holds. Do not send files again and do not delete any. The workflow does not complete a draft that has some of the files; the owner decides how to go on. |
| The tag, the draft or `main` changed meanwhile | Stop. Somebody else is at work. |
| The workflow or its scripts are wrong | Correct them on `main` by a reviewed pull request with a green run. The tag stays, and the new commit of `main` has the scripts. The correction needs a new rehearsal of the steps it changes. Then [tell the record](#when-the-scripts-were-corrected) and go on with `build`. `launcher.c` lies beside the scripts and is not one of them: for it, the next row applies. |
| The tagged source or its `launcher.c` is wrong | It cannot be corrected for this tag. The build takes the program's source from the tag, and it refuses scripts from a commit that changed `src/`, `app/`, `cbits/` or `launcher.c`. The tag stays where it is and the draft stays unpublished. The owner decides on a new version. |
| The release is given up | Leave the tag and the draft, and tell the owner. The README and the installation guide name this version, so `main` needs a correction. |

### After the publication

The files and the tag are final, even when a check fails. Say "published, verification failed" or "published, verification incomplete", never "not released".

| What happened | What to do |
| --- | --- |
| The verification itself is wrong | Correct it on `main` by a reviewed pull request. Then [tell the record](#when-the-scripts-were-corrected) and do step 7 again. If the fault is in a file that runs from the tag, stop: it cannot be corrected for this release, and the owner decides. |
| A published file or a documented command does not work | Tell the owner at once, with the platform and the evidence. A notice in the release notes and the README needs the owner's agreement. `publish.py` refuses further steps with this record once the notes are no longer the accepted ones. The correction is a new version. |
| The run of step 7 failed with `mise chose X, not Y, although the limit had ended` | mise still installs an older release. Do not count this as `pending`, and do not lift the age limit. Show the owner both versions, the platform and the time of the publication. |
| The public files are not the kept ones | Tell the owner at once and change nothing. |
| A runner was lost, a download or connection failed, or GitHub limited questions without a login, and the log says so | [Run step 7 again](#when-step-7-fails-for-a-reason-outside-of-the-release). |
| `publish` says that the release is public, but something else changed or another release is the latest | Do not publish again. [Look at it](#when-something-was-not-good-right-after-the-publication) first. |

### When step 7 fails for a reason outside of the release

This is only for a lost runner, a failed download or connection, or GitHub's limit for questions without a login. A wrong file, another version or a failed check says something about the release: the table above applies, and nothing is run again. `VERDICT: INCOMPLETE` and `VERDICT: SUPERSEDED` are not failures and do not belong here either.

1. Keep the log and the results of this attempt. `status` shows the number of the run and of the attempt. If there are no results, the second command says so.

   ```bash
   RUN=NUMBER_OF_THE_RUN
   ATTEMPT=NUMBER_OF_THE_ATTEMPT
   gh run view "$RUN" --attempt "$ATTEMPT" --log --repo shichirouji21/nokori-meter > "$RECORD/run-$RUN-$ATTEMPT.log"
   gh run download "$RUN" --repo shichirouji21/nokori-meter --dir "$RECORD/run-$RUN-$ATTEMPT"
   ```

2. If `status` shows an `OPEN` write, [settle it](#when-nobody-knows-whether-a-write-was-done) first.
3. After a limit, wait as long as the log says.
4. With an authorization for this, run all jobs of this run again:

   ```bash
   python3 .github/scripts/release/publish.py rerun --record "$RECORD" --authorization "WHO, WHEN, WHAT" &&
     python3 .github/scripts/release/publish.py wait --record "$RECORD" &&
     python3 .github/scripts/release/publish.py verdict --record "$RECORD"
   ```

The exit status means the same as in step 7. If it fails again, show both logs to the owner before anything else. Nothing is built, attached or published again: `build`, `keep` and `publish` have no place here, and they refuse.

### When something was not good right after the publication

The release is published, and the record says since when. Do not use `publish` again.

Right after the publication `publish` compares two things: that `main`, the tag, the release and its files are still as they were accepted, and that the latest release is the one you asked for. It makes both comparisons, whatever the first one finds, and the record keeps the results. As long as one of them is not good, `status` and `verdict` show it in a line that begins with `AFTER THE PUBLICATION`. That stops no step, because step 7 does not depend on it. `not confirmed` means that the comparison did not come to its end.

This looks again at what was not good, and only at that. It only reads:

```bash
python3 .github/scripts/release/publish.py settle --record "$RECORD"
```

GitHub may need some time for the latest release. If the line is still there after some minutes, show the output of `status` to the owner and wait for the decision. When a commit came to `main` during the publication, the line stays, and the owner has to know whose commit it was.

### When the scripts were corrected

A record names the commit whose scripts are used, at first the released one. Another commit counts only when it was reviewed, has a green run of `Portable Release Assets` for its pull request, is on `main`, follows from the released commit, and has the owner's agreement. Before the publication it also has to be the tip of `main`, and to leave `src/`, `app/`, `cbits/` and `launcher.c` as they are in the tag; afterwards `main` may be further on.

In a clean clone at that commit:

```bash
CORRECTED=COMMIT_WITH_THE_CORRECTED_SCRIPTS
(
  umask 022 &&
  python3 .github/scripts/release/publish.py tooling --record "$RECORD" --commit "$CORRECTED" --decision "WHO, WHEN, WHAT"
)
```

The released source and the tag stay. A former run no longer counts; the next one is a new run with its own authorization.

Some files run from the tag in a verification, before it checks out the scripts of the record. A correction of them does not reach a tag that is already there:

- `.github/workflows/release-binaries.yml`
- `.github/scripts/release/decide.py`, which decides what the run is for, and the files that it needs: `common.py`, `documented.py` and `github.py`

`tooling` says when the corrected commit changes one of these. Before the publication, `publish` then waits for the owner, who has to know that this release will be verified with the uncorrected files. If they are good enough for that:

```bash
python3 .github/scripts/release/publish.py tagged --record "$RECORD" --decision "WHO, WHEN, WHAT"
```

If they are not, this version cannot be verified after its publication as described here. The owner decides whether it is given up for a new one.

## Rehearse

Rehearse the full procedure at the release commit in a scratch repository. Obtain authorization for the named repository and each write. Only the following steps differ.

- Step 1 clones the scratch repository, names it with `--repo`, and says `--rehearsal` instead of `--pr`. The commit is pushed directly to the scratch repository's `main`. The names of the archives and the tag stay.
- The commands of the README and the installation guide are run with the scratch repository instead of the real one; the record shows them as they ran.
- Keep mise’s age limit in step 7. Only a separate, explicit rehearsal authorization allows `verify --waive-age` for the command without a version. With that option the command runs as written first. If mise refuses the release or installs an older one, the command runs once more without the limit. The result then says `passed, not as written`, and the verdict stays `INCOMPLETE`. Otherwise nothing is lifted.

A rehearsal shows that the steps work. It does not show the integration of the real repository, its addresses, or that a later build gives the same programs.
