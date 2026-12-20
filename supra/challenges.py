"""Practice challenges: small tasks with automatic answer checking.

Each challenge either checks what your program prints (given some typed input), or calls a function you
wrote. Your code runs in a separate Python process, so a mistake can't hurt the editor."""
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSplitter, QTextBrowser,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .icons import icon
from .theme import C

FOLDER_NAME = "Python Supra Challenges"
RUN_TIMEOUT = 6


@dataclass
class Challenge:
    id: str
    title: str
    level: str
    task: str                      # what to do (plain text; `code` in backticks)
    starter: str
    hints: list
    tests: list                    # IO: {"input": "3\n4\n", "expect": ["7"]}  FUNC: {"call": .., "expect": ..}
    kind: str = "io"               # "io" or "func"
    example: str = ""
    solution: str = ""
    learn: list = field(default_factory=list)


LEVELS = ["Starter", "Explorer", "Champion"]

CHALLENGES = [
    # ------------------------------------------------------------------ Starter
    Challenge("hello", "Hello, world!", "Starter",
              "Make your program print exactly:  `Hello, world!`",
              "# Print Hello, world!\n",
              ["Use print( ) with the text inside quotes.", 'print("Hello, world!")  — mind the comma and the !'],
              [{"input": "", "expect": ["Hello, world!"]}],
              solution='print("Hello, world!")\n', learn=["print"]),
    Challenge("greet", "Say hello to someone", "Starter",
              "Ask for the user's name with `input()`, then print `Hello, NAME!` using their name.",
              "# Ask for a name, then greet them\n",
              ["Store what input() gives back: name = input(\"What's your name? \")",
               'Join text with + or use an f-string: print(f"Hello, {name}!")'],
              [{"input": "Sam\n", "expect": ["Hello, Sam!"]}, {"input": "Priya\n", "expect": ["Hello, Priya!"]}],
              example="What's your name? Sam\nHello, Sam!",
              solution='name = input("What\'s your name? ")\nprint(f"Hello, {name}!")\n', learn=["input", "f-strings"]),
    Challenge("add", "Add two numbers", "Starter",
              "Ask for two whole numbers (two `input()`s) and print their sum.",
              "# Ask for two numbers and print the sum\n",
              ["input() always gives back text. \"3\" + \"4\" is \"34\"!",
               "Turn the text into a number first: a = int(input(\"First number: \"))"],
              [{"input": "3\n4\n", "expect": ["7"]}, {"input": "10\n-2\n", "expect": ["8"]},
               {"input": "0\n0\n", "expect": ["0"]}],
              example="First number: 3\nSecond number: 4\n7",
              solution='a = int(input("First number: "))\nb = int(input("Second number: "))\nprint(a + b)\n',
              learn=["int(input())"]),
    Challenge("even_odd", "Even or odd?", "Starter",
              "Ask for a whole number and print `even` if it is even, or `odd` if it is odd.",
              "number = int(input(\"Number: \"))\n",
              ["% gives the remainder of a division: 7 % 2 is 1.", "if number % 2 == 0:  means it's even."],
              [{"input": "4\n", "expect": ["even"]}, {"input": "7\n", "expect": ["odd"]},
               {"input": "0\n", "expect": ["even"]}, {"input": "-3\n", "expect": ["odd"]}],
              solution='number = int(input("Number: "))\nif number % 2 == 0:\n    print("even")\nelse:\n'
                       '    print("odd")\n', learn=["if / else", "%"]),
    Challenge("count", "Count to 10", "Starter",
              "Print the numbers 1 to 10, each on its own line.",
              "# Use a for loop\n",
              ["for i in range(...) repeats once for each number.", "range(1, 11) gives 1, 2, … 10 (it stops before 11)."],
              [{"input": "", "expect": [str(i) for i in range(1, 11)], "exact": True}],
              solution="for i in range(1, 11):\n    print(i)\n", learn=["for", "range"]),
    Challenge("countdown", "Rocket countdown", "Starter",
              "Ask for a number n, print n down to 1 (one per line), then print `Liftoff!`",
              "n = int(input(\"Count down from: \"))\n",
              ["range can count backwards: range(n, 0, -1)", "Put the Liftoff! print after the loop, not inside it."],
              [{"input": "3\n", "expect": ["3", "2", "1", "Liftoff!"]},
               {"input": "5\n", "expect": ["5", "4", "3", "2", "1", "Liftoff!"]}],
              solution='n = int(input("Count down from: "))\nfor i in range(n, 0, -1):\n    print(i)\nprint("Liftoff!")\n',
              learn=["range with a step"]),
    Challenge("times", "Times table", "Starter",
              "Ask for a number n and print its times table from 1 to 10 like:  `3 x 1 = 3`",
              "n = int(input(\"Which times table? \"))\n",
              ['An f-string makes it easy: print(f"{n} x {i} = {n * i}")'],
              [{"input": "3\n", "expect": [f"3 x {i} = {3 * i}" for i in range(1, 11)]},
               {"input": "7\n", "expect": [f"7 x {i} = {7 * i}" for i in range(1, 11)]}],
              solution='n = int(input("Which times table? "))\nfor i in range(1, 11):\n    print(f"{n} x {i} = {n * i}")\n',
              learn=["f-strings", "for"]),
    Challenge("triangle", "Star triangle", "Starter",
              "Ask for a number n and print a triangle of stars: 1 star on the first line, 2 on the next … n on the last.",
              "n = int(input(\"How tall? \"))\n",
              ["You can multiply text: \"*\" * 3 is \"***\".", "Loop i from 1 to n and print \"*\" * i."],
              [{"input": "3\n", "expect": ["*", "**", "***"], "exact": True},
               {"input": "5\n", "expect": ["*", "**", "***", "****", "*****"], "exact": True}],
              example="How tall? 3\n*\n**\n***",
              solution='n = int(input("How tall? "))\nfor i in range(1, n + 1):\n    print("*" * i)\n',
              learn=["text * number"]),
    # ------------------------------------------------------------------ Explorer
    Challenge("fizzbuzz", "FizzBuzz", "Explorer",
              "Print the numbers 1 to 20, but print `Fizz` instead of numbers divisible by 3, `Buzz` for numbers "
              "divisible by 5, and `FizzBuzz` for numbers divisible by both.",
              "for i in range(1, 21):\n    pass  # your code here\n",
              ["Check 'divisible by both' first (i % 15 == 0), or the Fizz check will catch 15 before it.",
               "Use if / elif / elif / else."],
              [{"input": "", "expect": ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7", "8", "Fizz", "Buzz", "11", "Fizz",
                                        "13", "14", "FizzBuzz", "16", "17", "Fizz", "19", "Buzz"], "exact": True}],
              solution='for i in range(1, 21):\n    if i % 15 == 0:\n        print("FizzBuzz")\n    elif i % 3 == 0:\n'
                       '        print("Fizz")\n    elif i % 5 == 0:\n        print("Buzz")\n    else:\n        print(i)\n',
              learn=["elif", "%"]),
    Challenge("rps", "Rock, paper, scissors judge", "Explorer",
              "Write a function `winner(player, cpu)` that gets two of \"rock\", \"paper\" or \"scissors\" and returns "
              "\"player\" if the player wins, \"cpu\" if the computer wins, or \"tie\".",
              'def winner(player, cpu):\n    # rock beats scissors, scissors beats paper, paper beats rock\n    return "tie"\n\n\n'
              'print(winner("rock", "scissors"))  # should print player\n',
              ["Handle the tie first: if player == cpu: return \"tie\"",
               "List the 3 ways the player can win: (\"rock\", \"scissors\"), (\"scissors\", \"paper\"), (\"paper\", \"rock\")",
               "if (player, cpu) in wins: return \"player\"   otherwise return \"cpu\""],
              [{"call": 'winner("rock", "scissors")', "expect": '"player"'},
               {"call": 'winner("rock", "paper")', "expect": '"cpu"'},
               {"call": 'winner("paper", "paper")', "expect": '"tie"'},
               {"call": 'winner("scissors", "paper")', "expect": '"player"'},
               {"call": 'winner("scissors", "rock")', "expect": '"cpu"'},
               {"call": 'winner("paper", "rock")', "expect": '"player"'}],
              kind="func",
              solution='def winner(player, cpu):\n    if player == cpu:\n        return "tie"\n'
                       '    wins = [("rock", "scissors"), ("scissors", "paper"), ("paper", "rock")]\n'
                       '    if (player, cpu) in wins:\n        return "player"\n    return "cpu"\n',
              learn=["def", "return", "tuples"]),
    Challenge("guess_hint", "Higher or lower?", "Explorer",
              "Write a function `hint(guess, secret)` that returns \"too low\", \"too high\" or \"correct\".",
              "def hint(guess, secret):\n    pass\n",
              ["Compare with <, > and ==.", "Each branch should return a text."],
              [{"call": "hint(3, 7)", "expect": '"too low"'}, {"call": "hint(9, 7)", "expect": '"too high"'},
               {"call": "hint(7, 7)", "expect": '"correct"'}, {"call": "hint(-1, 0)", "expect": '"too low"'}],
              kind="func",
              solution='def hint(guess, secret):\n    if guess < secret:\n        return "too low"\n'
                       '    if guess > secret:\n        return "too high"\n    return "correct"\n'),
    Challenge("grade", "Test grades", "Explorer",
              "Write `grade(score)` that returns \"A\" for 90 or more, \"B\" for 80 or more, \"C\" for 70 or more, "
              "and \"F\" otherwise.",
              "def grade(score):\n    pass\n",
              ["Check from the top down: if score >= 90 ... elif score >= 80 ..."],
              [{"call": "grade(95)", "expect": '"A"'}, {"call": "grade(90)", "expect": '"A"'},
               {"call": "grade(85)", "expect": '"B"'}, {"call": "grade(70)", "expect": '"C"'},
               {"call": "grade(69)", "expect": '"F"'}, {"call": "grade(0)", "expect": '"F"'}],
              kind="func",
              solution='def grade(score):\n    if score >= 90:\n        return "A"\n    elif score >= 80:\n'
                       '        return "B"\n    elif score >= 70:\n        return "C"\n    return "F"\n'),
    Challenge("vowels", "Count the vowels", "Explorer",
              "Write `count_vowels(text)` that returns how many vowels (a, e, i, o, u — upper or lower case) are in text.",
              "def count_vowels(text):\n    count = 0\n    # loop over each letter\n    return count\n",
              ["for letter in text: goes through each letter.", "letter.lower() in \"aeiou\" checks if it's a vowel."],
              [{"call": 'count_vowels("hello")', "expect": "2"}, {"call": 'count_vowels("PYTHON")', "expect": "1"},
               {"call": 'count_vowels("")', "expect": "0"}, {"call": 'count_vowels("Aardvark")', "expect": "3"}],
              kind="func",
              solution='def count_vowels(text):\n    count = 0\n    for letter in text:\n'
                       '        if letter.lower() in "aeiou":\n            count += 1\n    return count\n'),
    Challenge("reverse", "Backwards", "Explorer",
              "Write `backwards(text)` that returns the text reversed: backwards(\"cat\") gives \"tac\".",
              "def backwards(text):\n    pass\n",
              ["Slicing with a step of -1 reverses: text[::-1]", "Or build a new text: add each letter to the front."],
              [{"call": 'backwards("cat")', "expect": '"tac"'}, {"call": 'backwards("Python")', "expect": '"nohtyP"'},
               {"call": 'backwards("")', "expect": '""'}],
              kind="func", solution="def backwards(text):\n    return text[::-1]\n"),
    Challenge("biggest", "Find the biggest", "Explorer",
              "Write `biggest(numbers)` that returns the largest number in a list — without using max().",
              "def biggest(numbers):\n    best = numbers[0]\n    # look at every number\n    return best\n",
              ["Go through the list; whenever a number is bigger than best, make it the new best."],
              [{"call": "biggest([3, 9, 2])", "expect": "9"}, {"call": "biggest([-5, -2, -9])", "expect": "-2"},
               {"call": "biggest([7])", "expect": "7"}, {"call": "biggest([1, 5, 5, 4])", "expect": "5"}],
              kind="func",
              solution="def biggest(numbers):\n    best = numbers[0]\n    for n in numbers:\n        if n > best:\n"
                       "            best = n\n    return best\n"),
    # ------------------------------------------------------------------ Champion
    Challenge("average", "Average score", "Champion",
              "Write `average(scores)` that returns the average of a list of numbers, or 0 if the list is empty.",
              "def average(scores):\n    pass\n",
              ["sum(scores) adds them, len(scores) counts them.", "Check for an empty list first, or you'll divide by zero."],
              [{"call": "average([2, 4, 6])", "expect": "4"}, {"call": "average([1, 2])", "expect": "1.5"},
               {"call": "average([])", "expect": "0"}, {"call": "average([10])", "expect": "10"}],
              kind="func",
              solution="def average(scores):\n    if not scores:\n        return 0\n    return sum(scores) / len(scores)\n"),
    Challenge("dice", "Roll two dice", "Champion",
              "Write `roll_two()` that returns two random dice rolls (each 1 to 6) as a pair, like (3, 5).",
              "import random\n\n\ndef roll_two():\n    pass\n",
              ["random.randint(1, 6) rolls one die.", "return a, b  gives back a pair (a tuple)."],
              [{"call": "roll_two()", "check": "isinstance(r, tuple) and len(r) == 2 and all(isinstance(x, int) and "
                                              "1 <= x <= 6 for x in r)",
                "repeat": 60, "describe": "gives back two whole numbers from 1 to 6"},
               {"call": "len({roll_two() for _ in range(300)})", "check": "r > 20",
                "describe": "rolls are random (lots of different pairs)"}],
              kind="func",
              solution="import random\n\n\ndef roll_two():\n    return random.randint(1, 6), random.randint(1, 6)\n"),
    Challenge("password", "Strong password?", "Champion",
              "Write `strong(password)` that returns True if the password is at least 8 characters long AND "
              "contains at least one digit, otherwise False.",
              "def strong(password):\n    pass\n",
              ["len(password) >= 8 checks the length.", "any(ch.isdigit() for ch in password) checks for a digit."],
              [{"call": 'strong("sunshine7")', "expect": "True"}, {"call": 'strong("sunshine")', "expect": "False"},
               {"call": 'strong("abc12")', "expect": "False"}, {"call": 'strong("12345678")', "expect": "True"}],
              kind="func",
              solution="def strong(password):\n    return len(password) >= 8 and any(ch.isdigit() for ch in password)\n"),
    Challenge("words", "Word counter", "Champion",
              "Write `word_count(sentence)` that returns a dictionary of how many times each word appears "
              "(lowercase), e.g. word_count(\"the cat the\") gives {\"the\": 2, \"cat\": 1}.",
              "def word_count(sentence):\n    counts = {}\n    return counts\n",
              ["sentence.lower().split() gives a list of words.",
               "counts[word] = counts.get(word, 0) + 1 adds one to a word's count."],
              [{"call": 'word_count("the cat the")', "expect": '{"the": 2, "cat": 1}'},
               {"call": 'word_count("Hi hi HI")', "expect": '{"hi": 3}'},
               {"call": 'word_count("")', "expect": "{}"}],
              kind="func",
              solution="def word_count(sentence):\n    counts = {}\n    for word in sentence.lower().split():\n"
                       "        counts[word] = counts.get(word, 0) + 1\n    return counts\n"),
    Challenge("shopping", "Shopping list", "Champion",
              "Keep asking for items until the user types `done`. Then print `You need N items:` followed by "
              "each item on its own line.",
              "items = []\n",
              ["while True: with a break when the item is \"done\".", "items.append(item) adds to the list.",
               "After the loop: print(f\"You need {len(items)} items:\") then loop over items."],
              [{"input": "eggs\nmilk\ndone\n", "expect": ["You need 2 items:", "eggs", "milk"]},
               {"input": "done\n", "expect": ["You need 0 items:"]},
               {"input": "apples\npears\nplums\ndone\n", "expect": ["You need 3 items:", "apples", "pears", "plums"]}],
              solution='items = []\nwhile True:\n    item = input("Item: ")\n    if item == "done":\n        break\n'
                       '    items.append(item)\nprint(f"You need {len(items)} items:")\nfor item in items:\n'
                       '    print(item)\n'),
]
BY_ID = {c.id: c for c in CHALLENGES}


def file_name(ch):
    return f"{CHALLENGES.index(ch) + 1:02d}_{ch.id}.py"


def challenge_for_path(path):
    if not path:
        return None
    m = re.match(r"\d\d_(\w+)\.py$", os.path.basename(path))
    return BY_ID.get(m.group(1)) if m and os.path.basename(os.path.dirname(path)) == FOLDER_NAME else None


def starter_text(ch):
    task = re.sub(r"`([^`]*)`", r"\1", ch.task)
    lines = ["# Challenge: " + ch.title, "#"]
    words, line = task.split(), "#"
    for w in words:
        if len(line) + len(w) > 96:
            lines.append(line)
            line = "#"
        line += " " + w
    lines.append(line)
    lines += ["#", "# When you're ready, press \"Check my answer\" in the Practice panel.", "", ""]
    return "\n".join(lines) + ch.starter


# --------------------------------------------------------------------------- checking
_HARNESS = r'''
import builtins, contextlib, io, json, math, sys, traceback
spec = json.load(open(sys.argv[1], encoding="utf-8"))
def _no_input(prompt=""):
    raise RuntimeError("@@NEEDS_INPUT@@")
builtins.input = _no_input
ns = {"__name__": "__challenge__"}
path = spec["file"]
def emit(obj):
    sys.__stdout__.write("\n@@RESULT@@" + json.dumps(obj) + "\n")
    sys.__stdout__.flush()
try:
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(open(path, encoding="utf-8").read(), path, "exec"), ns)
except SystemExit:
    pass
except BaseException as e:
    tb = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == path]
    emit({"load_error": f"{type(e).__name__}: {e}", "line": tb[-1] if tb else None})
    sys.exit(0)
out = []
for t in spec["tests"]:
    fname = t["call"].split("(")[0].strip()
    first = fname.split()[-1] if fname else fname
    try:
        r = None
        ok = True
        for _ in range(t.get("repeat", 1)):
            with contextlib.redirect_stdout(io.StringIO()):
                r = eval(t["call"], ns)
            if "check" in t:
                ok = bool(eval(t["check"], {"r": r}))
            else:
                exp = eval(t["expect"])
                ok = r == exp or (isinstance(r, (int, float)) and not isinstance(r, bool) and
                                  isinstance(exp, (int, float)) and math.isclose(r, exp, rel_tol=1e-6))
            if not ok:
                break
        out.append({"ok": ok, "got": repr(r)[:300]})
    except NameError as e:
        out.append({"ok": False, "error": f"NameError: {e}"})
    except BaseException as e:
        if "@@NEEDS_INPUT@@" in str(e):
            out.append({"ok": False, "error": "@@NEEDS_INPUT@@"})
        else:
            tb = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == path]
            out.append({"ok": False, "error": f"{type(e).__name__}: {e}", "line": tb[-1] if tb else None})
emit({"results": out})
'''


def _norm(s):
    return re.sub(r"\s+", " ", s.strip()).casefold()


def _unpunct(s):
    return re.sub(r"[^\w\s]", "", _norm(s))


def _line_matches(out_line, expected):
    o, e = _norm(out_line), _norm(expected)
    if o == e:
        return True
    if o.endswith(e) and not o[len(o) - len(e) - 1:len(o) - len(e)].isalnum():
        return True          # after an input() prompt on the same line: "Name? Hello, Sam!"
    return False


def compare_output(output, expected, exact=False):
    """(ok, why) for a program's printed output against the expected lines (in order)."""
    lines = [ln for ln in output.replace("\r\n", "\n").split("\n") if ln.strip()]
    i = 0
    for e in expected:
        while i < len(lines) and not _line_matches(lines[i], e):
            i += 1
        if i >= len(lines):
            ue = _unpunct(e)
            close = next((ln for ln in lines if ue and (_unpunct(ln) == ue or _unpunct(ln).endswith(" " + ue))),
                         None)
            if close is not None:
                return False, f"Almost! Expected “{e}” but you printed “{close.strip()}”. Check the spelling, " \
                              f"spaces and punctuation."
            if not lines:
                return False, f"Expected “{e}” but your program didn't print anything."
            return False, (f"Expected a line “{e}” (in this order) but it wasn't printed. The last line your "
                           f"program printed was “{lines[-1].strip()[:80]}”.")
        i += 1
    if exact:
        extra = [ln for ln in lines if not any(_line_matches(ln, e) for e in expected)]
        if extra:
            return False, f"Your program also printed “{extra[0].strip()}”, which wasn't asked for."
    return True, ""


def _run(cmd, stdin_text, cwd):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(cmd, input=stdin_text, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=RUN_TIMEOUT, cwd=cwd, creationflags=flags, env=env)


def _error_summary(stderr, path):
    lines = [ln for ln in stderr.strip().splitlines() if ln.strip()]
    if not lines:
        return "", None
    last = lines[-1]
    line_no = None
    for ln in lines:
        m = re.search(r'File "([^"]+)", line (\d+)', ln)
        if m and os.path.normcase(m.group(1)) == os.path.normcase(path):
            line_no = int(m.group(2))
    return last, line_no


def friendly_error(err):
    if "EOFError" in err:
        return "Your program asked for input() more times than this test types in."
    if "@@NEEDS_INPUT@@" in err:
        return ("Your code calls input(), but this challenge tests your function directly. "
                "Remove the input() lines (test with print(...) instead).")
    if err.startswith("ValueError: invalid literal for int()"):
        return err + "  — int() got text that isn't a whole number."
    return err


def check(ch, code, interpreter):
    """Run every test. Returns {"passed": bool, "results": [(ok, label, detail)], "error": str, "line": int}."""
    interpreter = interpreter or sys.executable
    with tempfile.TemporaryDirectory(prefix="supra_check_") as tmp:
        path = os.path.join(tmp, "answer.py")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(code)
        results = []
        if ch.kind == "io":
            for n, t in enumerate(ch.tests, 1):
                typed = [x for x in t["input"].split("\n") if x]
                label = f"Test {n}" + (f": typing {', '.join(typed)}" if typed else "")
                try:
                    r = _run([interpreter, "-X", "utf8", path], t["input"], tmp)
                except subprocess.TimeoutExpired:
                    results.append((False, label, "Took longer than 6 seconds. Is there an endless loop, or does it "
                                                  "wait for more input than the test types?"))
                    continue
                except OSError as e:
                    return {"passed": False, "results": [], "error": f"Couldn't run Python: {e}", "line": None}
                if r.returncode != 0 and r.stderr.strip():
                    err, line = _error_summary(r.stderr, path)
                    detail = friendly_error(err) + (f"  (line {line})" if line else "")
                    results.append((False, label, detail))
                    continue
                ok, why = compare_output(r.stdout, t["expect"], t.get("exact", False))
                joined = len(typed) > 1 and all(re.fullmatch(r"-?\d+", x) for x in typed) and \
                    "".join(typed) in r.stdout
                if not ok and joined:
                    why += (" It looks like your numbers were joined together as text — use int(input(...)) to "
                            "turn what's typed into numbers.")
                results.append((ok, label, "Printed: " + " / ".join(t["expect"]) if ok else why))
        else:
            spec_path = os.path.join(tmp, "spec.json")
            harness = os.path.join(tmp, "harness.py")
            with open(spec_path, "w", encoding="utf-8") as f:
                json.dump({"file": path, "tests": ch.tests}, f)
            with open(harness, "w", encoding="utf-8") as f:
                f.write(_HARNESS)
            try:
                r = _run([interpreter, "-X", "utf8", harness, spec_path], "", tmp)
            except subprocess.TimeoutExpired:
                return {"passed": False, "results": [], "line": None,
                        "error": "Your code took longer than 6 seconds. Is there an endless loop?"}
            except OSError as e:
                return {"passed": False, "results": [], "error": f"Couldn't run Python: {e}", "line": None}
            m = re.search(r"@@RESULT@@(.*)", r.stdout)
            if not m:
                err, line = _error_summary(r.stderr, path)
                return {"passed": False, "results": [], "error": friendly_error(err) or "Your code didn't run.",
                        "line": line}
            data = json.loads(m.group(1))
            if "load_error" in data:
                return {"passed": False, "results": [], "error": friendly_error(data["load_error"]),
                        "line": data.get("line")}
            for t, res in zip(ch.tests, data["results"]):
                label = t.get("describe") or t["call"]
                if res.get("ok"):
                    detail = f"gave back {res.get('got')}" if "expect" in t else "works"
                elif res.get("error"):
                    err = res["error"]
                    fname = t["call"].split("(")[0]
                    if err.startswith("NameError") and f"'{fname}'" in err:
                        detail = f"There's no function called {fname}. Check the name after def."
                    else:
                        detail = friendly_error(err) + (f"  (line {res['line']})" if res.get("line") else "")
                else:
                    detail = f"gave back {res.get('got')}" + (f", expected {t['expect']}" if "expect" in t else "")
                results.append((bool(res.get("ok")), label, detail))
        return {"passed": bool(results) and all(r[0] for r in results), "results": results, "error": "", "line": None}


class _Checker(QObject):
    done = Signal(str, dict)

    def start(self, ch, code, interpreter):
        def work():
            try:
                res = check(ch, code, interpreter)
            except Exception as e:     # noqa: BLE001
                res = {"passed": False, "results": [], "error": f"{type(e).__name__}: {e}", "line": None}
            try:
                self.done.emit(ch.id, res)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name="challenge-check").start()


# --------------------------------------------------------------------------- panel
class ChallengesPanel(QWidget):
    openChallenge = Signal(str)          # challenge id: the window opens (or creates) its file
    askGemini = Signal(str)              # a prompt for the Gemini panel
    completed = Signal(str)

    def __init__(self, settings, code_getter, interpreter_getter, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.code_getter = code_getter               # () -> (path, code) of the current editor
        self.interpreter_getter = interpreter_getter
        self.current = None
        self._hints_shown = 0
        self._checker = _Checker()
        self._checker.done.connect(self._checked)
        self._checking = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QFrame()
        head.setObjectName("panelHeader")
        h = QVBoxLayout(head)
        h.setContentsMargins(12, 8, 12, 8)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("muted")
        h.addWidget(self.progress_label)
        self.progress = QProgressBar()
        self.progress.setMaximumHeight(6)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, len(CHALLENGES))
        self.progress.setStyleSheet(f"QProgressBar {{ background: {C['bg3']}; border: none; border-radius: 3px; }}"
                                    f"QProgressBar::chunk {{ background: {C['green']}; border-radius: 3px; }}")
        h.addWidget(self.progress)
        lay.addWidget(head)

        split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.itemSelectionChanged.connect(self._selected)
        self.tree.itemDoubleClicked.connect(lambda *_: self._start())
        split.addWidget(self.tree)

        detail = QWidget()
        d = QVBoxLayout(detail)
        d.setContentsMargins(10, 8, 10, 10)
        d.setSpacing(8)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.anchorClicked.connect(self._link)
        d.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.start_btn = QPushButton(icon("run", "green"), "Start")
        self.start_btn.setToolTip("Open this challenge's file (it's created the first time)")
        self.start_btn.clicked.connect(self._start)
        self.check_btn = QPushButton(icon("check", "white"), "Check my answer")
        self.check_btn.setProperty("accent", True)
        self.check_btn.setToolTip("Run the tests on the code in the editor")
        self.check_btn.clicked.connect(self.check_current)
        row.addWidget(self.start_btn)
        row.addWidget(self.check_btn, 1)
        d.addLayout(row)
        row2 = QHBoxLayout()
        self.hint_btn = QPushButton("Hint")
        self.hint_btn.clicked.connect(self._hint)
        self.gemini_btn = QPushButton(icon("sparkle", "accent"), "Ask Gemini")
        self.gemini_btn.setToolTip("Gemini gives you a hint about your code, without the answer")
        self.gemini_btn.clicked.connect(self._ask_gemini)
        row2.addWidget(self.hint_btn)
        row2.addWidget(self.gemini_btn)
        d.addLayout(row2)
        split.addWidget(detail)
        split.setSizes([220, 420])
        lay.addWidget(split, 1)
        self._results_html = ""
        self._scroll_down = False
        self.refresh()

    # ------------------------------------------------------------------ list
    def done_ids(self):
        return set(self.settings.get("challenges_done") or [])

    def refresh(self):
        done = self.done_ids()
        keep = self.current.id if self.current else None
        self.tree.blockSignals(True)
        self.tree.clear()
        first_open = None
        for level in LEVELS:
            group = QTreeWidgetItem([level])
            group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            items = [c for c in CHALLENGES if c.level == level]
            n_done = sum(c.id in done for c in items)
            group.setText(0, f"{level}   {n_done}/{len(items)}")
            group.setForeground(0, Qt.GlobalColor.gray)
            self.tree.addTopLevelItem(group)
            for c in items:
                it = QTreeWidgetItem([f"{CHALLENGES.index(c) + 1}. {c.title}"])
                it.setData(0, Qt.ItemDataRole.UserRole, c.id)
                it.setIcon(0, icon("check", "green") if c.id in done else icon("circle", "muted"))
                group.addChild(it)
                if c.id == keep:
                    self.tree.setCurrentItem(it)
                if first_open is None and c.id not in done:
                    first_open = it
            group.setExpanded(True)
        if not keep and first_open is not None:
            self.tree.setCurrentItem(first_open)
        self.tree.blockSignals(False)
        self.progress.setValue(len(done & set(BY_ID)))
        self.progress_label.setText(f"Practice challenges — {len(done & set(BY_ID))} of {len(CHALLENGES)} done")
        self._selected()

    def select(self, cid):
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            for j in range(g.childCount()):
                if g.child(j).data(0, Qt.ItemDataRole.UserRole) == cid:
                    self.tree.setCurrentItem(g.child(j))
                    return

    def _selected(self):
        it = self.tree.currentItem()
        cid = it.data(0, Qt.ItemDataRole.UserRole) if it else None
        ch = BY_ID.get(cid)
        if ch is None:
            return
        if ch is not self.current:
            self.current = ch
            self._hints_shown = 0
            self._results_html = ""
        self._render()

    # ------------------------------------------------------------------ details
    def _render(self):
        ch = self.current
        if ch is None:
            self.text.setHtml("")
            return
        done = ch.id in self.done_ids()
        task = html.escape(ch.task)
        task = re.sub(r"`([^`]*)`", lambda m: f"<code style='color:{C['yellow']}'>{m.group(1)}</code>", task)
        parts = [f"<div style='font-size:13pt; font-weight:600'>{html.escape(ch.title)}"
                 + (f"  <span style='color:{C['green']}'>✔ done</span>" if done else "") + "</div>",
                 f"<div style='color:{C['muted']}'>{ch.level} · "
                 + ("checks what your program prints" if ch.kind == "io" else "checks your function") + "</div>",
                 f"<p>{task}</p>"]
        if ch.example:
            ex = html.escape(ch.example).replace("\n", "<br>")
            parts.append(f"<div style='color:{C['muted']}'>Example:</div><pre style='background:{C['bg0']};"
                         f"padding:6px; color:{C['text']}'>{ex}</pre>")
        for i in range(min(self._hints_shown, len(ch.hints))):
            parts.append(f"<p><span style='color:{C['yellow']}'>💡 Hint {i + 1}:</span> {html.escape(ch.hints[i])}</p>")
        if done and ch.solution:
            parts.append(f"<p><a href='solution' style='color:{C['accent']}'>Show a sample answer</a></p>")
        if self._results_html:
            parts.append(self._results_html)
        self.text.setHtml("".join(parts))
        if self._scroll_down:
            self._scroll_down = False
            bar = self.text.verticalScrollBar()
            bar.setValue(bar.maximum())
        self.hint_btn.setEnabled(self._hints_shown < len(ch.hints))
        self.hint_btn.setText(f"Hint ({self._hints_shown}/{len(ch.hints)})")
        self.check_btn.setEnabled(not self._checking)
        self.gemini_btn.setEnabled(bool(self.settings.get("gemini_api_key")))
        self.gemini_btn.setToolTip("Gemini gives you a hint about your code, without the answer"
                                   if self.settings.get("gemini_api_key") else "Add a Gemini API key in Settings first")

    def _link(self, url):
        if url.toString() == "solution" and self.current:
            sol = html.escape(self.current.solution)
            self._results_html = (f"<div style='color:{C['muted']}'>One way to do it (yours can be different!):</div>"
                                  f"<pre style='background:{C['bg0']}; padding:6px'>{sol}</pre>")
            self._scroll_down = True
            self._render()

    def _hint(self):
        if self.current and self._hints_shown < len(self.current.hints):
            self._hints_shown += 1
            self._scroll_down = not self._results_html
            self._render()

    def _start(self):
        if self.current:
            self.openChallenge.emit(self.current.id)

    def _ask_gemini(self):
        ch = self._challenge_for_editor() or self.current
        if not ch:
            return
        _path, code = self.code_getter()
        last = re.sub(r"<[^>]+>", " ", self._results_html)
        last = re.sub(r"\s+", " ", html.unescape(last)).strip()
        prompt = (f"I'm doing a Python practice challenge: \"{ch.title}\". The task: {re.sub(r'`', '', ch.task)}\n\n"
                  f"Here is my code so far:\n```python\n{code}\n```\n"
                  + (f"\nThe checker said: {last[:800]}\n" if last else "")
                  + "\nGive me ONE short hint about what to change or try next. Don't give me the full answer "
                    "and don't edit my file.")
        self.askGemini.emit(prompt)

    def _challenge_for_editor(self):
        path, _code = self.code_getter()
        return challenge_for_path(path)

    # ------------------------------------------------------------------ checking
    def check_current(self):
        path, code = self.code_getter()
        ch = challenge_for_path(path)
        if ch is not None and ch is not self.current:
            self.select(ch.id)
        ch = ch or self.current
        if ch is None or code is None:
            self._results_html = f"<p style='color:{C['yellow']}'>Open your answer in the editor first (press Start).</p>"
            self._render()
            return
        if not code.strip() or code.strip() == starter_text(ch).strip():
            self._results_html = (f"<p style='color:{C['yellow']}'>Write your answer in the editor first — "
                                  f"then press Check.</p>")
            self._render()
            return
        self._checking = True
        self.check_btn.setText("Checking…")
        self._results_html = f"<p style='color:{C['muted']}'>Running the tests…</p>"
        self._render()
        self._checker.start(ch, code, self.interpreter_getter())

    def _checked(self, cid, res):
        self._checking = False
        self.check_btn.setText("Check my answer")
        ch = BY_ID[cid]
        rows = []
        if res.get("error"):
            line = res.get("line")
            rows.append(f"<p style='color:{C['red']}'>✘ {html.escape(res['error'])}"
                        + (f" (line {line})" if line else "") + "</p>")
        for ok, label, detail in res.get("results", []):
            color = C["green"] if ok else C["red"]
            rows.append(f"<div style='margin:3px 0'><span style='color:{color}'>{'✔' if ok else '✘'}</span> "
                        f"<b>{html.escape(label)}</b><br><span style='color:{C['text_dim'] if ok else C['text']}'>"
                        f"{html.escape(detail)}</span></div>")
        if res.get("passed"):
            first_time = cid not in self.done_ids()
            rows.insert(0, f"<p style='font-size:12pt; color:{C['green']}'><b>🎉 All tests passed — challenge "
                           f"complete!</b></p>")
            if first_time:
                done = sorted(self.done_ids() | {cid})
                self.settings.set("challenges_done", done)
                nxt = next((c for c in CHALLENGES if c.id not in done), None)
                if nxt:
                    rows.append(f"<p style='color:{C['muted']}'>Next up: {html.escape(nxt.title)}</p>")
                self.completed.emit(cid)
        else:
            n_ok = sum(r[0] for r in res.get("results", []))
            if res.get("results"):
                rows.insert(0, f"<p style='color:{C['yellow']}'><b>{n_ok} of {len(res['results'])} tests passed.</b> "
                               f"Keep going!</p>")
        self._results_html = "<hr>" + "".join(rows)
        self._scroll_down = True
        if res.get("passed") and cid in self.done_ids():
            cur = self.current
            self.refresh()
            if cur:
                self.select(cur.id)
        self._render()
