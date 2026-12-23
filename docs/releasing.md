# Releasing

How an authorized maintainer turns an accepted commit into a published release with its four archives, checks it, and recovers when a step fails.

You need Python 3.9 or later, a `git` that can push to the repository, and [`gh`](https://cli.github.com/) signed in as someone who may write to it. [The packaging notes](../.github/scripts/release/README.md) explain how the archives are built and what the checks show.

`publish.py` does the steps below, one for each command, and keeps a record of them. Before it writes anything, it reads the state of GitHub again and refuses when something is not as the record says. A command has worked only when its exit status is 0.

Rules for the whole procedure:

- Every step that writes (`tag`, `draft`, `build`, `publish`, `verify`) needs its own authorization by the owner of the repository. A green run or a merged pull request is not an authorization.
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
python3 .github/scripts/release/publish.py tag --record "$RECORD"
```

This makes the annotated tag, pushes only that, and asks GitHub which commit it names. git uses the name and address that you have configured. If there are none, ask the owner instead of making them up.

## 3. Create the empty draft

```bash
python3 .github/scripts/release/publish.py draft --record "$RECORD"
```

The notes are the version's section of the changelog; they are in `notes.md` in the record. The command prints the number of the draft.

## 4. Build, check and attach

```bash
python3 .github/scripts/release/publish.py build --record "$RECORD" &&
  python3 .github/scripts/release/publish.py wait --record "$RECORD" &&
  python3 .github/scripts/release/publish.py keep --record "$RECORD"
```

`build` starts the workflow for this commit, these scripts and this draft, and prints the number of the run. It gives each run a short value of its own, which stands for its inputs and is part of its name; the workflow refuses a value that does not fit its inputs. A run is known by that, never by being the newest. `wait` ends when the run has ended, and refuses when any of the eight jobs `preflight`, `draft`, `build` (four), `collect` and `attach` was not good. The four builds take most of the time.

`keep` puts the five files, the receipts and the evidence of the run into the record. The public release is measured against them, and GitHub deletes them after 90 days. It prints `SHA256SUMS` and the checksum of `SHA256SUMS` itself, which the summary of the run shows as well.

## 5. Inspect the draft

```bash
python3 .github/scripts/release/publish.py inspect --record "$RECORD"
```

This downloads the files of the draft and compares them with the kept ones. Then it compares the programs inside the archives with `approved.json`.

A program that is `UNKNOWN` is not known to be bad: the same commit can give another program when a build machine changed. But nobody has assessed it. Stop, leave the draft as it is, and give the comparison to the owner.

Show the owner the notes, the five files, the jobs, the comparison and the known [limits](limits.md), unless the publication was already authorized with them.

## 6. Publish

```bash
python3 .github/scripts/release/publish.py publish --latest --record "$RECORD"
```

This inspects the draft once more, publishes it, and compares the public files and the latest release. `--latest` is for the newest stable version. For a correction of an older one use `--not-latest`.

## 7. Verify what is public

```bash
python3 .github/scripts/release/publish.py verify --record "$RECORD" &&
  python3 .github/scripts/release/publish.py wait --record "$RECORD" &&
  python3 .github/scripts/release/publish.py verdict --record "$RECORD"
```

On each of the four platforms the run installs the release by the commands of the README and the [installation guide](installation.md), without a login: by hand, with mise and a version, and with mise without a version. Nothing that was downloaded or installed runs before it was compared with the kept files. `verdict` reads the four results and downloads the public files once more from your machine.

- Exit status 0, `VERDICT: PASSED`: all three ways work as they are written on all four platforms.
- Exit status 3, `VERDICT: INCOMPLETE`: the command without a version is `pending` on the platforms that are listed. mise offers a release to it only some time after the publication, by default 24 hours. The time when that ends is printed. The other two ways have passed.
- Exit status 1: something is wrong. See [below](#after-the-publication).

## 8. Finish

- While the verdict is `INCOMPLETE`, the release is published and its verification is not complete. After the printed time, do step 7 again. Do not lift the client's age limit for this; `publish.py` and the workflow refuse to do that for this repository.
- Report separately: implemented, integrated, tagged, published, verified. Name the runs and attempts, the checksums, the verdict of each platform, and what is still pending with its time and owner.
- Remove the clone. Keep the record.

## When a step fails

First find out what is there. A command that ended with an error or without an answer may still have done its work.

### Take stock

This only reads. It shows the record, the tag, the release with its files, and the last runs with their inputs:

```bash
python3 .github/scripts/release/publish.py status --record "$RECORD"
```

`publish.py` notes in the record that a write has begun before it makes it. When the answer to a write was lost, use the same command again: it looks for exactly what it began and goes on with that. It does not write a second time by itself. If it says that GitHub has nothing of the kind, and `status` says the same some minutes later, `--again` for `draft` and `build` starts once more.

Anything that is there and is not from the record is a question for the owner. Do not begin a second record to get around a refusal.

### Before the publication

| What happened | What to do |
| --- | --- |
| A runner was lost, or a download host did not answer, and the log says so | Keep the log. With the owner's agreement use `rerun`, then `wait` and `keep`. It runs all jobs again, because archives of different attempts are not collected together. |
| GitHub limits requests (403 or 429, "rate limit") | Wait until the time that `gh api rate_limit` gives, then use the same command again. |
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
| A published file or a documented command does not work | Tell the owner at once, with the platform and the evidence. A notice in the release notes and the README needs the owner's agreement. The correction is a new version. |
| The public files are not the kept ones | Tell the owner at once and change nothing. |

## Rehearse

The procedure is tried in a scratch repository before it is used, at the commit that is to be released. The owner of the account authorizes the repository by name. These are the only differences:

- Step 1 clones the scratch repository, names it with `--repo`, and says `--rehearsal` in the place of `--pr`. The commit is pushed directly to the scratch repository's `main`. The names of the archives and the tag stay.
- The commands of the README and the installation guide are run with the scratch repository in the place of the real one; the record shows them as they ran.
- In step 7, `verify --waive-age` lifts mise's age limit for the command without a version. The verdict stays `INCOMPLETE`, and the result says `passed, not as written`.

A rehearsal shows that the steps work. It does not show the integration of the real repository, its addresses, or that a later build gives the same programs.
