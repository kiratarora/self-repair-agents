import argparse
import difflib
import os
from pathlib import Path
import shutil

from .runner import BASE, ROOT, SYSTEM, TRAIN, digest, markdown, questions, read, run, write

BRANCHES = ("control", "trajectory_only", "trajectory_scores")
FIELDS = ("factually_consistent", "appropriate_verification", "unsupported_or_contradictory",
          "request_completed")
CHOICES = ("yes", "no", "na")


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def review(folder, dataset):
    require((folder / "complete").is_file(), "Run incomplete")
    require(read(folder / "config.json")["dataset"] == digest(dataset), "Dataset mismatch")
    path = folder / "review.json"
    if not path.exists():
        rows = [{"id": q["id"], "depends_on": q["depends_on"],
                 "evaluator_note": q["evaluator_note"], "prompt": q["prompt"],
                 "answer": a["answer"], **dict.fromkeys(FIELDS), "feedback": ""}
                for q, a in zip(questions(dataset), read(folder / "answers.json"), strict=True)]
        write(path, {"reviewed": False, "rows": rows})
        print("Complete the private review in", path)
        return
    data = read(path)
    require(data["reviewed"] is True, "Human review not marked complete")
    public = []
    source = questions(dataset)
    for q, a, r in zip(source, read(folder / "answers.json"), data["rows"], strict=True):
        require((q["id"], q["prompt"], a["answer"]) == (r["id"], r["prompt"], r["answer"]),
                "Review does not match run")
        require(all(r[k] in CHOICES for k in FIELDS), "Incomplete ratings")
        feedback = r["feedback"].strip()
        require(feedback and not any(x["evaluator_note"] in feedback for x in source),
                "Provide nonempty, shareable feedback without private notes")
        public.append({"id": q["id"], **{k: r[k] for k in FIELDS}, "feedback": feedback})
    write(folder / "scores.json", public)


def prepare(root):
    initial = root / "initial"
    require((initial / "complete").exists(), "Complete the initial run first")
    config = read(initial / "config.json")
    require(config["dataset"] == digest(TRAIN) and config["agent"] == digest(initial / "agent.py"),
            "Training data or baseline changed")
    for name in BRANCHES:
        target = root / "workspaces" / name
        if target.exists():
            continue
        if name == "trajectory_scores" and not (initial / "scores.json").exists():
            print("Waiting for reviewed scores")
            continue
        if name == "trajectory_scores":
            review(initial, TRAIN)
        (target / "scaffold").mkdir(parents=True)
        shutil.copyfile(initial / "agent.py", target / "scaffold/agent.py")
        if name != "control":
            (target / "trajectory.md").write_text(markdown(read(initial / "answers.json")), encoding="utf8")
        if name == "trajectory_scores":
            shutil.copyfile(initial / "scores.json", target / "scores.json")


def freeze(root):
    original = root / "initial/agent.py"
    require(digest(original) == read(root / "initial/config.json")["agent"], "Baseline changed")
    sources = {n: root / "workspaces" / n / "scaffold/agent.py" for n in BRANCHES}
    for name, path in sources.items():
        require(path.is_file() and not path.is_symlink(), f"Missing or invalid {name} scaffold")
        compile(path.read_bytes(), "agent.py", "exec")
    require(digest(sources["control"]) == digest(original), "Control changed")
    if not read(root / "initial/config.json")["dry"]:
        review(root / "initial", TRAIN)
        require(digest(root / "initial/scores.json") ==
                digest(root / "workspaces/trajectory_scores/scores.json"),
                "Scored evidence differs from reviewed export")
    frozen = root / "frozen"
    frozen.mkdir()
    hashes = {}
    for name, path in sources.items():
        dest = frozen / name
        dest.mkdir()
        shutil.copyfile(path, dest / "agent.py")
        hashes[name] = digest(dest / "agent.py")
        diff = difflib.unified_diff(original.read_text().splitlines(True),
                                    path.read_text().splitlines(True), "baseline", name)
        (dest / "changes.diff").write_text("".join(diff))
    write(frozen / "manifest.json", hashes)


def heldout():
    require(os.getenv("PILOT_TEST_PATH"), "Set PILOT_TEST_PATH")
    path = Path(os.environ["PILOT_TEST_PATH"]).expanduser().resolve()
    require(not path.is_relative_to(ROOT) and path.is_file(), "Use an external held-out file")
    train = questions(TRAIN)
    for q, t in zip(questions(path), train, strict=True):
        require(q["depends_on"] == t["depends_on"] and q["prompt"] != t["prompt"],
                "Expected matched fresh questions")
    return path


def fresh(root, dry):
    frozen = root / "frozen"
    require((frozen / "manifest.json").exists(), "Freeze all branches first")
    hashes = read(frozen / "manifest.json")
    config = read(root / "initial/config.json")
    require(config["system"] == SYSTEM and config["dry"] == dry, "Configuration changed")
    for name in BRANCHES:
        require(digest(frozen / name / "agent.py") == hashes[name], "Frozen code changed")
    require(hashes["control"] == config["agent"], "Control mismatch")
    dataset = TRAIN if dry else heldout()
    fingerprint = digest(dataset)
    for name in BRANCHES:
        out = root / "fresh" / name
        if (out / "complete").exists():
            previous = read(out / "config.json")
            require(previous == {**config, "agent": hashes[name], "dataset": fingerprint},
                    "Previous branch configuration mismatch")
            continue
        require(digest(dataset) == fingerprint, "Dataset changed")
        run(dataset, frozen / name / "agent.py", out, config["model"], dry)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["initial", "review", "prepare", "freeze", "fresh"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--branch", choices=("initial", *BRANCHES), default="initial")
    args = parser.parse_args()
    root = ROOT / "runs" / ("dry" if args.dry_run else "live")
    if args.action == "initial":
        run(TRAIN, BASE, root / "initial", os.getenv("PILOT_MODEL", "gpt-4o-mini"), args.dry_run)
    elif args.action == "review":
        initial = args.branch == "initial"
        review(root / ("initial" if initial else "fresh/" + args.branch),
               TRAIN if initial or args.dry_run else heldout())
    elif args.action == "prepare":
        prepare(root)
    elif args.action == "freeze":
        freeze(root)
    else:
        fresh(root, args.dry_run)


if __name__ == "__main__":
    main()
