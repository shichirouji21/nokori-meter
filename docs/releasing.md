# Releasing

How an authorized maintainer turns an accepted commit into a published release with its four archives, checks it, and recovers when a step fails.

The commands are for `bash` or `zsh`. They need `curl`, Python 3.9 or later, a `git` that can push to the repository, and [`gh`](https://cli.github.com/) signed in as someone who may write to it. [The packaging notes](../.github/scripts/release/README.md) explain how the archives are built and what the checks show.

Rules for the whole procedure:

- Every write (tag, draft, dispatch, publication) needs its own authorization by the owner of the repository. A green run or a merged pull request is not an authorization.
- Read the state of GitHub again before each write. When something is not as described here, stop and take [stock](#take-stock) instead of repeating a step.
- Nothing is ever moved, overwritten, forced or deleted: no tag, no release, no file of a release.
- The tag is public from step 2 on. The release and its files are public from step 6 on, and final.

## Prepare the release

This is done in the pull request, before the procedure starts:

- `nokori-meter.cabal` has the new version. `CHANGELOG.md` begins with an empty `## Unreleased` and then the section `## X.Y.Z`, which becomes the release notes. The badge in `README.md`, the commands in [installation](installation.md) and the versions in `test/Test/Executable.hs` follow. This checks them:

  ```bash
  python3 .github/scripts/release/preflight.py source . ""
  ```

- The pull request has a green run of `Portable Release Assets`, which builds and checks the four archives of its head commit, and a green run of `CI`.
- The owner integrates exactly that commit: the tip of `main` becomes the accepted commit itself, by a fast-forward. The merge, squash and rebase buttons of GitHub can make another commit, for which there is no evidence. If a branch rule prevents the fast-forward, stop and ask the owner; do not work around it.

  ```bash
  git fetch origin
  git merge-base --is-ancestor origin/main "$COMMIT" && git push origin "${COMMIT}:refs/heads/main"
  ```

The handoff for the release names the values of step 1 and brings two files:

| File | What it is |
| --- | --- |
| `approved.json` | the checksums of the programs that were tested, for each target |
| `collection.json` of each run that tested them | the receipts from which it was made |

`approved.json` is made from the `collection-N` artifacts of the runs whose programs were tested and accepted:

```bash
python3 .github/scripts/release/identities.py approve collection-*.json > approved.json
```

## 1. Set the values and check the integration

Fill in the accepted commit, all 40 digits, and the number of its pull request. The first line makes a refusal count when its output also goes to a file:

```bash
set -o pipefail
REPO=shichirouji21/nokori-meter
TAG=v1.0.0
COMMIT=ACCEPTED_COMMIT
PR=PULL_REQUEST_NUMBER
```

Work in a fresh clone, and keep records in a directory that outlives it. Run this where `approved.json` is:

```bash
RECORD=$HOME/nokori-meter-release-$TAG
mkdir -p "$RECORD" && cp approved.json "$RECORD/" &&
  git clone "https://github.com/$REPO.git" nokori-meter-release && cd nokori-meter-release
```

```bash
export GH_TOKEN=$(gh auth token)
gh repo view "$REPO" --json nameWithOwner,defaultBranchRef,visibility,viewerPermission
gh pr view "$PR" -R "$REPO" --json state,baseRefName,headRefOid,mergedAt
git fetch origin && git rev-parse origin/main
```

Go on only when all of this holds:

- the default branch is `main`, and you may write;
- the pull request is `MERGED` into `main`, and its `headRefOid` is `$COMMIT`;
- `origin/main` is `$COMMIT`, all 40 digits. A later tip, or a squashed commit with the same files, is another commit: stop.

Check out the commit, test the scripts, and check the versions and documented commands:

```bash
git checkout --detach "$COMMIT" && test "$(git rev-parse HEAD)" = "$COMMIT" && test -z "$(git status --porcelain)"
python3 -B .github/scripts/release/selftest.py
python3 -B .github/scripts/release/preflight.py source . "$TAG"
```

On a first attempt neither the tag nor a release exists. Both commands must succeed and print nothing:

```bash
git ls-remote --exit-code origin "refs/tags/$TAG"; test $? -eq 2
gh api --paginate "repos/$REPO/releases" --jq ".[] | select(.tag_name == \"$TAG\") | [.id, .draft] | @tsv"
```

If either exists, this is not a first attempt: go to [stock](#take-stock).

## 2. Tag the commit

```bash
git tag -a "$TAG" -m "Nokori Meter $TAG" "$COMMIT" && git push origin "refs/tags/$TAG"
test "$(python3 -B .github/scripts/release/github.py commit --repo "$REPO" --tag "$TAG")" = "$COMMIT" && echo "tagged $COMMIT"
```

git uses the name and address that you have configured. If there are none, ask the owner instead of making them up.

## 3. Create the empty draft

The notes are the version's section of the changelog:

```bash
python3 -B -c 'import sys; sys.path.insert(0, ".github/scripts/release"); import preflight
print(preflight.changelog_section(open("CHANGELOG.md", encoding="utf-8").read(), sys.argv[1]), end="")' "${TAG#v}" > "$RECORD/notes.md"
test -s "$RECORD/notes.md" && cat "$RECORD/notes.md" &&
  gh release create "$TAG" -R "$REPO" --draft --verify-tag --title "Nokori Meter $TAG" --notes-file "$RECORD/notes.md"
```

GitHub may list a new draft only after some seconds. This finds the one empty draft for the tag and prints its number:

```bash
ID=$(python3 -B .github/scripts/release/github.py draft --repo "$REPO" --tag "$TAG" --commit "$COMMIT") && echo "$ID" | tee "$RECORD/release-id"
```

## 4. Build, check and attach

`TOOLING` is the commit whose workflow and scripts run. For a first publication it is `$COMMIT`. The run starts only when `main` is still at that commit:

```bash
TOOLING=$COMMIT
SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ)
test "$(git ls-remote origin refs/heads/main | cut -f1)" = "$TOOLING" &&
  gh workflow run release-binaries.yml -R "$REPO" --ref main -f action=build-and-attach -f release_tag="$TAG" \
    -f expected_source_sha="$COMMIT" -f expected_tooling_sha="$TOOLING"
```

`gh` prints the address of the new run, with its number at the end. Do not take the number from the top of a list of runs. Fill it in; this checks by workflow, commit and inputs that it is the run you started:

```bash
RUN=RUN_NUMBER
python3 -B .github/scripts/release/github.py run --repo "$REPO" --tag "$TAG" --commit "$COMMIT" --tooling "$TOOLING" \
  --action build-and-attach --id "$RUN" | tee "$RECORD/build-run"
```

If `gh` printed no address, use `--since "$SINCE"` in place of `--id "$RUN"`. It prints the one run that fits, and refuses when there is none yet or more than one.

```bash
gh run watch "$RUN" -R "$REPO" --exit-status
gh run view "$RUN" -R "$REPO" --json attempt,conclusion,headSha,jobs --jq '.attempt, .conclusion, .headSha, (.jobs[] | "\(.conclusion) \(.name)")' | tee "$RECORD/build-jobs"
```

`preflight`, `draft`, the four `build` jobs, `collect` and `attach` are `success`; `public` and `verify` are `skipped`. Read the logs of the four builds as well: each ends with a receipt that says what was checked.

Keep the trusted files now. The public release is measured against them, and GitHub deletes them after 90 days. `ATTEMPT` is the attempt printed above:

```bash
ATTEMPT=1
gh run download "$RUN" -R "$REPO" -n "release-bundle-$ATTEMPT" -D "$RECORD/bundle"
gh run download "$RUN" -R "$REPO" -n "collection-$ATTEMPT" -D "$RECORD/collection"
for t in macos-arm64 macos-x64 linux-arm64 linux-x64; do gh run download "$RUN" -R "$REPO" -n "evidence-$t-$ATTEMPT" -D "$RECORD/evidence-$t"; done
MANIFEST=$(python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$RECORD/bundle/SHA256SUMS")
echo "$MANIFEST" | tee "$RECORD/manifest-sha256"; cat "$RECORD/bundle/SHA256SUMS"
```

`$MANIFEST` is the checksum that the job `collect` shows in the summary of the run.

## 5. Inspect the draft

Compare the draft, file by file and after a download, with the kept bundle. Then compare the programs inside the archives with the ones that were tested:

```bash
python3 -B .github/scripts/release/github.py inspect --repo "$REPO" --tag "$TAG" --commit "$COMMIT" --id "$ID" --bundle "$RECORD/bundle" | tee "$RECORD/draft"
python3 -B .github/scripts/release/identities.py check --approved "$RECORD/approved.json" --bundle "$RECORD/bundle" --tag "$TAG" | tee "$RECORD/identities"
```

Both must end with exit status 0. A program that is `UNKNOWN` is not known to be bad: the same commit can give another program when a build machine changed. But nobody has assessed it. Stop, leave the draft as it is, and give the comparison to the owner.

Show the owner the notes, the five files, the jobs, the comparison and the known [limits](limits.md), unless the publication was already authorized with them.

## 6. Publish

```bash
python3 -B .github/scripts/release/github.py inspect --repo "$REPO" --tag "$TAG" --commit "$COMMIT" --id "$ID" --bundle "$RECORD/bundle" &&
  gh release edit "$TAG" -R "$REPO" --draft=false --latest
python3 -B .github/scripts/release/github.py inspect --repo "$REPO" --tag "$TAG" --commit "$COMMIT" --id "$ID" --bundle "$RECORD/bundle" --published
gh release view "$TAG" -R "$REPO" --json isDraft,publishedAt,url | tee "$RECORD/published"
```

`--latest` is for a release that is the newest stable version. Leave it out for a correction of an older one.

## 7. Verify what is public

```bash
SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ)
gh workflow run release-binaries.yml -R "$REPO" --ref main -f action=verify-published -f release_tag="$TAG" \
  -f expected_source_sha="$COMMIT" -f expected_tooling_sha="$TOOLING" -f expected_manifest_sha256="$MANIFEST"
```

Take the number of the run as in step 4, check it with `--action verify-published`, and wait for the run to end. `preflight`, `public` and the four `verify` jobs are `success`; `draft`, `build`, `collect` and `attach` are `skipped`. On each platform the run installs the release by the commands of the README and the [installation guide](installation.md), without a token: by hand, with mise and a version, and with mise without a version.

Read the verdict of each platform, not only the color of the run. Fill in the number of this run, and its attempt if it is not the first:

```bash
VERIFY=RUN_NUMBER
VERIFY_ATTEMPT=1
for t in macos-arm64 macos-x64 linux-arm64 linux-x64; do
  gh run download "$VERIFY" -R "$REPO" -n "public-$t-$VERIFY_ATTEMPT" -D "$RECORD/public-$t"
  python3 -c 'import json, sys; r = json.load(open(sys.argv[1])); print(r["target"], r["verdict"], {k: v["state"] + (" until " + v["until"] if "until" in v else "") for k, v in r["routes"].items()})' "$RECORD/public-$t/public.json"
done
```

- `passed`: all three ways work as they are written.
- `incomplete`: the command without a version is `pending`. mise offers a release to it only some time after the publication, by default 24 hours. The time when that ends is in the result. The other two ways have passed.

Compare the files once more from your own machine, without a login:

```bash
mkdir "$RECORD/anonymous" && (cd "$RECORD/anonymous" && for f in $(cut -c67- "$RECORD/bundle/SHA256SUMS") SHA256SUMS; do
  env -u GH_TOKEN curl -q -fsSLO "https://github.com/$REPO/releases/download/$TAG/$f" || exit 1; done) && diff -r "$RECORD/bundle" "$RECORD/anonymous" && echo "the public files are the kept ones"
```

## 8. Finish

- While a platform is `incomplete`, the release is published and its verification is not complete. After the time in the result, dispatch step 7 again. Do not lift the client's age limit for this; the workflow refuses to do that for this repository.
- Report separately: implemented, integrated, tagged, published, verified. Name the runs and attempts, the checksums, the verdict of each platform, and what is still pending with its time and owner.
- Remove the clone. Keep `$RECORD`.

## When a step fails

First find out what is there. A command that ended with an error or without an answer may still have done its work.

### Take stock

These commands only read:

```bash
git ls-remote origin refs/heads/main "refs/tags/$TAG" "refs/tags/$TAG^{}"
gh api --paginate "repos/$REPO/releases" --jq ".[] | select(.tag_name == \"$TAG\") | {id, draft, published_at, assets: [.assets[] | {name, size, state, digest}]}"
gh run list -R "$REPO" --workflow release-binaries.yml --limit 20 --json databaseId,attempt,displayTitle,status,conclusion,headSha,createdAt
```

Compare the result with the handoff and with `$RECORD`. Go on from the first step that is not done yet, when everything before it is exactly as this procedure leaves it: the annotated tag at `$COMMIT`, one draft for it, and either no file or the five files of the kept bundle. Anything else is a question for the owner.

### Before the publication

| What happened | What to do |
| --- | --- |
| A runner was lost, or a download host did not answer, and the log says so | Keep the log. With the owner's agreement, run all of its jobs again: `gh run rerun "$RUN" -R "$REPO"`. Do not use `--failed`, because archives of different attempts are not collected together. `ATTEMPT` is then the next number. |
| GitHub limits requests (403 or 429, "rate limit") | Wait until the time that `gh api rate_limit` gives, then take stock. |
| A test or a check failed | Do not run it again to get a pass. Leave the draft unpublished and report the failure with its evidence. |
| `attach` stopped part of the way | The log lists what the draft holds. Do not send files again and do not delete any. Give the list to the owner. The workflow does not complete a draft that has some of the files; the owner decides how to go on. |
| The tag, the draft or `main` changed meanwhile | Stop. Somebody else is at work. |
| The workflow or its scripts are wrong | Correct them on `main` by a reviewed pull request with a green run. The tag stays. Then `TOOLING` is the new commit of `main` and `COMMIT` stays; the workflow takes both. The correction needs a new rehearsal of the steps it changes. |
| The tagged source is wrong | The tag stays where it is and the draft stays unpublished. The owner decides on a new version. |
| The release is given up | Leave the tag and the draft, and tell the owner. The README and the installation guide say that archives exist from this version on, so `main` needs a correction. |

### After the publication

The files and the tag are final, even when a check fails. Say "published, verification failed" or "published, verification incomplete", never "not released".

| What happened | What to do |
| --- | --- |
| The verification itself is wrong | Correct it on `main` by a reviewed pull request, then dispatch step 7 again with the new `TOOLING`. |
| A published file or a documented command does not work | Tell the owner at once, with the platform and the evidence. A notice in the release notes and the README needs the owner's agreement. The correction is a new version. |
| The public files are not the kept ones | Tell the owner at once and change nothing. |

## Rehearse

The procedure is tried in a scratch repository before it is used, at the commit that is to be released. The owner of the account authorizes the repository by name. These are the only differences:

- `REPO` is the scratch repository. The names of the archives and the tag stay.
- There is no pull request to check in step 1: the commit is pushed directly to the scratch repository's `main`.
- The commands of the README and the installation guide are run with the scratch repository in the place of the real one; the record shows them as they ran.
- In step 7, `-f waive_age=true` lifts mise's age limit for the command without a version. The verdict stays `incomplete`, and the result says `passed, not as written`.

A rehearsal shows that the steps work. It does not show the integration of the real repository, its addresses, or that a later build gives the same programs.
