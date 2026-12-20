# Patch notes

Every Python Supra update, newest first. To update, download the newest `Python Supra Setup.exe` from the [Releases page](../../releases/latest) and run it. It installs over the old version and keeps your settings, Gemini key and file history.

---

## 1.2.1: 20 new themes (18 December 2026)

**New**
- **20 new themes, so there are 26 in all.**
  - **Dark:** Deep Ocean, Volcano, Neon Arcade, Space Station, Royal Purple, Sakura Night, Terminal Green, Amber Terminal, Arctic Night, Chocolate, Galaxy, Slate, Retro Console, Ink and Blueprint.
  - **Light:** Sunny Day, Mint, Lavender, Sky Blue and Peach.
- **Tidier theme list.** In **Settings → Appearance** the dark themes come first, then a divider, then the light themes, each marked "(light)".

**Improved**
- **Every theme passes a readability check.** Text, code colours, selected text and buttons all have enough contrast against their background.

---

## 1.2.0: the big learning update (10 December 2026)

**New**
- **Mistake spotter.** While you type, likely mistakes get a red or yellow underline with a plain-English explanation. It catches things like a missing `()` after `input`, a module used before it's imported, `=` instead of `==`, and a loop that never stops. **Ctrl+.** fixes the mistake under the cursor, and **Ctrl+Shift+M** lists them all.
- **Hover help and Go to Definition.** Hover over a name to see what it does and what to pass it, with friendly explanations for common Python and pygame functions. **F12** or Ctrl+click jumps to where it's made, and **Alt+Left** comes back.
- **Gemini suggestions as you type.** Turn on **Gemini → Suggest Code As I Type**. Grey suggestions appear after a short pause: **Tab** accepts, **Ctrl+Right** accepts one word, Esc hides it.
- **20 practice challenges** at three levels: Starter, Explorer and Champion. Open them with **Ctrl+Shift+L**, then press **Check my answer** (Ctrl+Alt+Enter). Gemini can give a hint without giving the answer away.
- **Tidy my code.** **Shift+Alt+F** fixes indentation, spacing and blank lines in one step, and one Ctrl+Z undoes it. It can also run every time you save.
- **Search and rename.** **Ctrl+Shift+F** searches every file in your folder, with Replace all. **F2** renames a variable, function or class in every file that uses it, after showing you what will change.
- **Pixel sprite editor.** **Ctrl+Alt+P** opens it. It has pencil, eraser, fill, colour picker, line, box, mirror drawing and animation frames. **Insert Code** writes the pygame or ursina code that loads your sprite.
- **Themes and fonts.** **Settings → Appearance** has six themes and lets you pick any installed code font.

**Fixed**
- Go to Definition could open Python's own files (like `random.py`) as normal editable tabs, and Rename could have changed them. Both now leave Python's own files alone.

---

## 1.1.2: no more crashes from endless loops (10 December 2026)

**Fixed**
- **A program that prints nonstop can no longer crash your PC's other apps.** Before, an endless loop that printed text made Python Supra use more and more memory until Windows ran out and other apps crashed.
  - The Output panel now keeps only the newest output and shows a note saying how much it skipped.
  - Memory stays low, and Stop (Shift+F5) ends the program in under half a second.
  - Programs that print a lot but finish still show everything.

---

## 1.1.1: faster Gemini (9 December 2026)

**Improved**
- **Gemini answers simple questions in about 4 to 5 seconds instead of 25.**
  - Models that are busy or slow are skipped for a while, and Python Supra remembers this after a restart.
  - **Quick answers** (on by default) has Gemini think less before replying. You can switch it off in **Settings → Gemini AI**.
  - If a model hasn't started replying after 5 seconds, a backup model is asked too.

---

## 1.1.0: installer and game tools (8 December 2026)

**New**
- **A real installer.** `Python Supra Setup.exe` installs Python Supra as a normal Windows app with Desktop and Start menu shortcuts and an "Open with Python Supra" option when you right-click a `.py` file. It doesn't need an administrator password, and you can uninstall it from **Settings → Apps**.
- **ursina works on new Pythons.** **Packages → Set Up ursina** installs Python 3.13 next to your Python, then files that use ursina run and autocomplete with it automatically.
- **Export as .exe.** **File → Export as .exe** packs your game and its images and sounds into one program that friends can play without Python.
- **Restart on save.** While your game is running, Ctrl+S restarts it with the new code.
- **Image and sound previews.** Click an image or sound in the Explorer to see or hear it. **Insert code** writes the line that loads it.
- **Approve Gemini's edits.** Gemini's changes show up in red and green, and nothing changes until you press **Accept**.
- **Gemini can run your program** to see the output and errors, then check that its fix works.
- **File History** (Ctrl+Alt+H) keeps a version every time you open or save a file, and before Gemini changes it. You can bring back any version.

**Fixed**
- **Gemini no longer gets stuck on "Thinking".** Busy models are skipped, a backup model is asked if one is slow, and it remembers the model that worked. You also see a live timer, and Stop works straight away.
- **Gemini can read, edit and create files** in your project. Every edit can be undone with Ctrl+Z.
- **Typing answers for `input()` is clearer.** When your program runs, the input box gets the cursor and lights up green.
- **`***` looked wrong.** The middle star of three in a row was drawn raised, because of the code font. Python Supra now uses Cascadia Mono, so text always looks exactly as you typed it.
- **Easier to start.** `Start Python Supra.bat` starts it on any PC. If it can't start, it shows a message and writes a `crash.log` instead of closing silently.

---

## 1.0.0: first version (8 December 2026)

- **Editor:** coloured code, autocomplete that knows real names (like `pygame.`), auto-indent, find and replace, and a red underline for syntax errors as you type.
- **Files:** an Explorer panel, tabs, recent files, and starter templates for pygame and ursina games.
- **Run (F5):** coloured output, an input box for `input()`, clickable error lines, and a one-click **Install** button when a module is missing.
- **Debug (F6):** breakpoints (with conditions), stepping, variables, watches and the call stack. It pauses on crashes so you can look around.
- **Packages:** one-click install for pygame-ce, pygame and ursina, plus any other package.
- **Gemini:** chat about your code, or use **Explain**, **Fix error**, **Improve** and **Comment**. Your API key is saved only on your computer.
- **Look:** a dark grey developer theme and the Python Supra logo.
