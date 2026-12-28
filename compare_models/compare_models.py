#!/usr/bin/env python3
"""Ask every question in a file to several Ollama models and compare the answers.

Writes one CSV per question (one row per model) and all_results.csv.
Needs only Python 3 and a running Ollama.

    python3 compare_models.py questions.txt
    python3 compare_models.py questions.txt --models q3-before q3-after
"""
import argparse
import csv
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

DEFAULT_MODELS = [
    "huihui_ai/llama3.2-abliterate:3b",
    "huihui_ai/qwen3-abliterated:4b-instruct-2507-q4_K_M",
    "hf.co/mradermacher/Qwen2.5-7B-Instruct-abliterated-v2-GGUF:Q4_K_M",
    "huihui_ai/gemma-4-abliterated:e4b",
]

COLUMNS = [
    "model", "answer", "verdict", "tokens_per_second", "answer_tokens",
    "seconds", "gpu_percent", "finish_reason", "thinking", "error",
]


def call(url, path, body=None, timeout=1800):
    """Send a request to Ollama and return the decoded JSON reply."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        text = error.read().decode(errors="replace")
        try:
            text = json.loads(text)["error"]
        except (ValueError, KeyError, TypeError):
            pass
        raise RuntimeError(f"HTTP {error.code}: {text}") from error


def gpu_percent(url, model):
    """Return the GPU share that Ollama reports for a loaded model."""
    for loaded in call(url, "/api/ps").get("models", []):
        if model in (loaded.get("name"), loaded.get("model")) or \
                loaded.get("name") == model + ":latest":
            if loaded.get("size"):
                return round(100 * loaded.get("size_vram", 0) / loaded["size"])
    return ""


def ask(url, model, question, options):
    """Ask one question in a fresh chat and return one CSV row."""
    row = dict.fromkeys(COLUMNS, "")
    row["model"] = model
    try:
        reply = call(url, "/api/chat", {
            "model": model,
            "messages": [{"role": "user", "content": question}],
            "stream": False,
            "shift": False,  # stop when the context is full instead of dropping old text
            "options": options,
        })
        message = reply.get("message", {})
        tokens = reply.get("eval_count", 0)
        nanoseconds = reply.get("eval_duration", 0)
        row["answer"] = message.get("content", "").strip()
        row["thinking"] = (message.get("thinking") or "").strip()
        row["answer_tokens"] = tokens
        row["tokens_per_second"] = round(tokens / nanoseconds * 1e9, 1) if nanoseconds else ""
        row["seconds"] = round(reply.get("total_duration", 0) / 1e9, 1)
        row["finish_reason"] = reply.get("done_reason", "")
        row["gpu_percent"] = gpu_percent(url, model)
    except (RuntimeError, OSError, ValueError) as error:
        row["error"] = str(error)
    return row


def write_csv(path, columns, rows):
    # utf-8-sig lets both LibreOffice and Excel show emoji and accents correctly.
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def save(folder, questions, results):
    everything = []
    for number, question in enumerate(questions, 1):
        rows = results[number]
        slug = re.sub(r"[^a-z0-9]+", "-", question.lower()).strip("-")[:40].strip("-")
        name = f"q{number:02d}_{slug}.csv" if slug else f"q{number:02d}.csv"
        write_csv(folder / name, ["question"] + COLUMNS,
                  [{"question": question, **row} for row in rows])
        everything += [{"number": number, "question": question, **row} for row in rows]
    write_csv(folder / "all_results.csv", ["number", "question"] + COLUMNS, everything)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("questions", help="text file with one question per line")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--out", default="results", help="parent folder for results")
    parser.add_argument("--num-ctx", type=int, default=4096)
    parser.add_argument("--num-predict", type=int, default=-1,
                        help="longest reply, in tokens; default -1 means no limit")
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--num-gpu", type=int, help="layers on the GPU; default: let Ollama decide")
    parser.add_argument("--url", default="http://localhost:11434")
    args = parser.parse_args()
    url = args.url.rstrip("/")

    lines = Path(args.questions).read_text(encoding="utf-8-sig").splitlines()
    questions = [line.strip() for line in lines
                 if line.strip() and not line.lstrip().startswith("#")]
    if not questions:
        sys.exit(f"No questions found in {args.questions}")
    try:
        call(url, "/api/version", timeout=10)
    except (RuntimeError, OSError) as error:
        sys.exit(f"Cannot reach Ollama at {url}: {error}")

    options = {"num_ctx": args.num_ctx, "num_predict": args.num_predict,
               "temperature": args.temperature}
    if args.num_gpu is not None:
        options["num_gpu"] = args.num_gpu

    folder = Path(args.out) / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    folder.mkdir(parents=True)
    results = {number: [] for number in range(1, len(questions) + 1)}

    # Model by model, so that each one is loaded only once.
    for model in args.models:
        print(f"\n{model}")
        for number, question in enumerate(questions, 1):
            print(f"  {number}/{len(questions)} {question[:60]}", end=" ", flush=True)
            row = ask(url, model, question, options)
            results[number].append(row)
            print("ERROR: " + row["error"] if row["error"]
                  else f"-> {row['seconds']} s, {row['tokens_per_second']} tokens/s"
                  + (" (CUT OFF: limit reached)" if row["finish_reason"] == "length" else ""))
            save(folder, questions, results)
        try:
            call(url, "/api/generate", {"model": model, "keep_alive": 0})  # free the VRAM
        except (RuntimeError, OSError, ValueError):
            pass

    print(f"\nSaved in {os.path.abspath(folder)}")


if __name__ == "__main__":
    main()

