# Releasing

How an authorized maintainer turns an accepted commit into a published release with its four archives, checks it, and recovers when a step fails.

You need Python 3.9 or later, `git` with your name and address configured, and [`gh`](https://cli.github.com/) signed in to github.com as someone who may write to the repository. [The packaging notes](../.github/scripts/release/README.md) explain how the archives are built and what the checks show.

`publish.py` does the steps below, one for each command, and keeps a record of them. A command has worked only when its exit status is 0.

Before each write it checks that the clone, the record and GitHub are still what was accepted, and it checks again afterwards. It sends each write once, to `https://api.github.com` and the repository of the record; the remotes of the clone and the settings of `gh` do not change that. GitHub cannot do several of these steps as one. Somebody else's change between a check and a write is therefore possible, and the check afterwards can only report it.

Rules for the whole procedure:

- Every step that writes (`tag`, `draft`, `build`, `rerun`, `publish`, `verify`) needs its own authorization by the owner of the repository. Say with `--authorization` who gave it, when and for what, in place of `WHO, WHEN, WHAT` below; this goes into the record. A green run or a merged pull request is not an authorization.
- One person releases, with one record. Nobody else changes `main` from step 1 to the first verdict of step 7, nor later while step 7 is repeated. Nobody else changes the tag or the release, or starts the release workflow, until the procedure is finished.
- Nothing is ever moved, overwritten, forced or deleted: no tag, no release, no file of a release.
- The tag is public from step 2 on. The release and its files are public from step 6 on, and final.

## Prepare the release

This is done in the pull request, before the procedure starts:

- `nokori-meter.cabal` has the new version. `CHANGELOG.md` begins with an empty `## Unreleased` and then the section `## X.Y.Z`, which becomes the release notes. The badge in `README.md`, the commands in [installation](installation.md) and the versions that the tests expect follow. This checks them:

  ```bash
  python3 .github/scripts/release/preflight.py source . ""
  ```

- The pull request has a green run of `Portable Release Assets`, which builds and checks the four archives of its head commit, and a green run of `CI`.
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
RECORD=$HOME/nokori-meter-release-v1.0.0
```

Work in a fresh clone. The record is a directory outside of it. Run this where `approved.json` is:

```bash
git clone https://github.com/shichirouji21/nokori-meter.git nokori-meter-release &&
  cd nokori-meter-release && git checkout --detach "$COMMIT"
```

```bash
python3 .github/scripts/release/publish.py begin --record "$RECORD" --repo shichirouji21/nokori-meter --tag v1.0.0 \
  --commit "$COMMIT" --pr "$PR" --approved ../approved.json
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

`build` starts the workflow for this commit, these scripts and this draft, and prints the number of the run. Each run has a short value in its name that stands for its inputs, and the workflow refuses a value that does not fit them. `publish.py` knows a run by this value, never by being the newest. `wait` ends when the run has ended, and refuses when any of the eight jobs `preflight`, `draft`, `build` (four), `collect` and `attach` was not good. The four builds take most of the time.

`keep` puts the five files, the receipts and the evidence of the run into the record. The public release is measured against them, and GitHub deletes its copies after 90 days. It prints `SHA256SUMS` and the checksum of `SHA256SUMS` itself, which the summary of the run shows as well.

## 5. Inspect the draft

```bash
python3 .github/scripts/release/publish.py inspect --record "$RECORD"
```

This downloads the files of the draft and compares them with the kept ones. Then it compares the programs inside the archives with `approved.json`.

A program that is `UNKNOWN` is not known to be bad: the same commit can give another program when a build machine changed. But nobody has assessed it. Stop, leave the draft as it is, and give the comparison to the owner.

Show the owner the notes, the five files, the jobs, the comparison and the known [limits](limits.md), unless the publication was already authorized with them.

## 6. Publish

```bash
python3 .github/scripts/release/publish.py publish --latest --record "$RECORD" --authorization "WHO, WHEN, WHAT"
```

This inspects the draft once more and publishes it by its number, without changing anything else in it. Then it compares the public files, the notes and the latest release. `--latest` is for the newest stable version. For a correction of an older one use `--not-latest`. Step 7 cannot pass for such a release, because the command without a version never installs it. Agree with the owner how it is to be verified before you publish it.

## 7. Verify what is public

```bash
python3 .github/scripts/release/publish.py verify --record "$RECORD" --authorization "WHO, WHEN, WHAT" &&
  python3 .github/scripts/release/publish.py wait --record "$RECORD" &&
  python3 .github/scripts/release/publish.py verdict --record "$RECORD"
```

On each of the four platforms the run installs the release by the commands of the README and the [installation guide](installation.md), without a login: by hand, with mise and a version, and with mise without a version. Nothing that was downloaded or installed runs before it was compared with the kept files. `verdict` reads the four results and downloads the public files once more from your machine. From `verify` to `verdict`, `main` has to stay at the commit whose scripts the record names. If it moves, see [below](#when-main-moves-after-the-publication).

- Exit status 0, `VERDICT: PASSED`: all three ways work as they are written on all four platforms.
- Exit status 3, `VERDICT: INCOMPLETE`: on the platforms that are listed, mise refused the command without a version because of the age of this release, by default until 24 hours after the publication. The result there is `pending`, or `passed, not as written` when a rehearsal lifted the limit. The time when the limit ends is printed. The other two ways have passed.
- Exit status 1: something is wrong. See [below](#after-the-publication). `wait` ends with it when the run failed, and there is no verdict then.

mise refuses only when no release is old enough. If an earlier release is, the command without a version installs that one and says nothing about the new one. This is another version and not `pending`: the run fails, and there is no verdict. It cannot happen with v1.0.0, the first release. Expect it with a later version during its first 24 hours.

## 8. Finish

- While the verdict is `INCOMPLETE`, the release is published and its verification is not complete. After the printed time, do step 7 again, with a new authorization. If `main` has another commit by then, [this](#when-main-moves-after-the-publication) comes first. Do not lift the client's age limit for this; `publish.py` and the workflow refuse to do that for this repository.
- Report separately: implemented, integrated, tagged, published, verified. Name the runs and attempts, the checksums, the verdict of each platform, and what is still pending with its time and owner.
- Remove the clone. Keep the record.

## When a step fails

First find out what is there. A command that ended with an error or without an answer may still have done its work.

### Take stock

This only reads. It shows the record, the tag, the release with its files, and the last runs:

```bash
python3 .github/scripts/release/publish.py status --record "$RECORD"
```

When there is no record yet, name the repository and the tag instead:

```bash
python3 .github/scripts/release/publish.py status --repo shichirouji21/nokori-meter --tag v1.0.0
```

`check --record "$RECORD"` makes the comparison that comes before each write, and nothing else. It names the first thing that is not as it was accepted.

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

One abandoned write is not looked for: the tag object, the first of the two writes of `tag`. Until a tag names it, it does not appear among the tags of the repository, and it changes nothing if it arrives late. The tag itself, `refs/tags/v1.0.0`, is looked for before each write.

When GitHub answers that it refuses a write (a status from 400 to 499, except 408), nothing was written and nothing stays open. Remove the cause and do the step again, if the authorization covers that.

### Before the publication

| What happened | What to do |
| --- | --- |
| A runner was lost, or a download host did not answer, and the log says so | Keep the log. With the owner's authorization use `rerun`, then `wait` and `keep`. It runs all jobs again, because archives of different attempts are not collected together. |
| GitHub limits requests (403 or 429, "rate limit") | Wait until the time that `gh api rate_limit` gives. If `status` shows no open write, use the same command again. |
| A test or a check failed | Do not run it again to get a pass. Leave the draft unpublished and report the failure with its evidence. |
| `attach` stopped part of the way | `status` lists what the draft holds. Do not send files again and do not delete any. The workflow does not complete a draft that has some of the files; the owner decides how to go on. |
| The tag, the draft or `main` changed meanwhile | Stop. Somebody else is at work. |
| The workflow or its scripts are wrong | Correct them on `main` by a reviewed pull request with a green run. The tag stays, and the new commit of `main` has the scripts. The correction needs a new rehearsal of the steps it changes, and the owner's agreement. Then, in a clone at the new commit, `tooling --commit` and that commit tells the record to use its scripts. The released source stays. Go on with `build`. |
| The tagged source is wrong | The tag stays where it is and the draft stays unpublished. The owner decides on a new version. |
| The release is given up | Leave the tag and the draft, and tell the owner. The README and the installation guide say that archives exist from this version on, so `main` needs a correction. |

### After the publication

The files and the tag are final, even when a check fails. Say "published, verification failed" or "published, verification incomplete", never "not released".

| What happened | What to do |
| --- | --- |
| The verification itself is wrong | Correct it on `main` by a reviewed pull request. Then, in a clone at the new commit, use `tooling --commit` and that commit, and do step 7 again. |
| A published file or a documented command does not work | Tell the owner at once, with the platform and the evidence. A notice in the release notes and the README needs the owner's agreement. `publish.py` refuses further steps with this record once the notes are no longer the accepted ones. The correction is a new version. |
| The run of step 7 failed with `mise chose the release X, not Y` | mise installed another version. Do not count this as `pending`, and do not lift the age limit. Show the owner both versions, the platform and the time of the publication. If this release is only too young, the owner can authorize step 7 again after 24 hours. |
| The public files are not the kept ones | Tell the owner at once and change nothing. |
| A runner was lost, a download or connection failed, or GitHub limited questions without a login, and the log says so | [Run step 7 again](#when-step-7-fails-for-a-reason-outside-of-the-release). |
| `publish` says that the release is public, but another one is the latest | Do not publish again. [Look at it](#when-the-latest-release-is-not-confirmed) first. |

### When step 7 fails for a reason outside of the release

This is only for a lost runner, a failed download or connection, or GitHub's limit for questions without a login. A wrong file, another version or a failed check says something about the release: the table above applies, and nothing is run again. `VERDICT: INCOMPLETE` with exit status 3 is not a failure and does not belong here either.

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

### When the latest release is not confirmed

The release is published, and the record says since when. Do not use `publish` again. This only reads:

```bash
gh api repos/shichirouji21/nokori-meter/releases/latest --jq .tag_name
```

GitHub may need some time. When it names the release that step 6 was to make the latest, go on with step 7; `verdict` makes the comparison again. If it still names another one after some minutes, show that and the output of `status` to the owner, and wait for the decision.

### When `main` moves after the publication

The release is not affected, but `verify` and `verdict` refuse with `main is at` and the new commit. Do not move `main` back.

- If it moved before `verify`, no run was started.
- If it moved after `verify`, the run goes on with the scripts that it began with. Use `wait`, so that the record says how it ended. This run gets no verdict, even if it was good. The record keeps it, and GitHub keeps its results for 90 days.

Being the tip of `main` does not make a commit reviewed. To go on:

1. Find out who changed what. `status` shows the commit of the record as `tooling`. Compare `.github/workflows/release-binaries.yml` and `.github/scripts/release/` in both commits.
2. The new commit needs a review and a green run of `Portable Release Assets` for its pull request. The owner has to agree that this release is verified with its scripts.
3. In a clean clone at that commit, use `tooling --commit` and that commit. The former run then no longer counts.
4. With a new authorization, do step 7 from the beginning. This is a new run.

If `main` moves again, start over with 1.

## Rehearse

The procedure is tried in a scratch repository before it is used, at the commit that is to be released. The owner of the account authorizes the repository by name. These are the only differences:

- Step 1 clones the scratch repository, names it with `--repo`, and says `--rehearsal` instead of `--pr`. The commit is pushed directly to the scratch repository's `main`. The names of the archives and the tag stay.
- The commands of the README and the installation guide are run with the scratch repository instead of the real one; the record shows them as they ran.
- In step 7, `verify --waive-age` allows mise's age limit to be lifted for the command without a version. The command runs as written first. If mise refuses it for the age of the release, it runs once more without the limit. The result then says `passed, not as written`, and the verdict stays `INCOMPLETE`. If mise does not refuse, nothing is lifted.

A rehearsal shows that the steps work. It does not show the integration of the real repository, its addresses, or that a later build gives the same programs.
