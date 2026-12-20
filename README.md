<p align="center"><img src="supra/assets/logo_256.png" width="110" alt="Python Supra logo"></p>

<h1 align="center">Python Supra</h1>

A developer-style Python IDE (grey by default, 25 more themes to pick from) for writing, running and debugging Python. It's aimed at games made with **pygame / pygame-ce** and **ursina**, and has **Gemini** built in.

![Python Supra with a pygame file open, showing the mistake spotter and the Problems panel](docs/screenshot.png)

## Download

Get **`Python Supra Setup.exe`** from the [latest release](../../releases/latest) and run it. It's a Windows app (tested on Windows 11). To run your programs you also need [Python](https://www.python.org/downloads/) installed.

Windows may show a blue *"Windows protected your PC"* screen, because the setup isn't signed with a paid certificate. Click **More info**, then **Run anyway**.

## What's new in 1.2.1

- **20 new themes, so there are 26 in all.** There are 15 new dark ones, like Neon Arcade, Volcano and Terminal Green, and 5 new light ones, like Mint and Sky Blue.
- **Tidier theme list** in **Settings → Appearance**, with the dark themes first and then the light ones.

Every update so far is in the [patch notes](PATCH_NOTES.md).

## Run it from the code

```powershell
python -m pip install -r requirements.txt
python main.py
```

To start it without a console window, double-click **`Python Supra.pyw`**. Or use **Help → Create Desktop Shortcut** to get an icon with the Supra logo.

### Installer

**`Python Supra Setup.exe`** installs Python Supra as a normal Windows app (`PythonSupra.exe`): it asks where to put it, adds Desktop / Start menu shortcuts and an "Open with Python Supra" right-click entry for `.py` files, and registers it under **Settings → Apps → Installed apps** so it can be uninstalled. No administrator rights are needed. To build the setup yourself:

```powershell
python -m pip install pyinstaller
python installer/build_installer.py dist
```

## What's inside

| Area | Features |
|---|---|
| Editor | Syntax colours, line numbers, current-line and bracket highlighting, indent guides, smart indent, auto-closing brackets and quotes, autocomplete (Ctrl+Space; uses jedi, so `pygame.` shows real names), live syntax-error underline, find/replace with regex (Ctrl+F / Ctrl+H), go to line, comment toggle, duplicate/move/delete line, Ctrl+wheel zoom |
| Mistake spotter | While you type, likely mistakes get a red (error) or yellow (warning) underline with a plain-English explanation: misspelled names, missing `:` or brackets, `=` instead of `==`, forgotten `()` on calls, mixing text and numbers, and more. Hover an underline for details; **Ctrl+.** applies the suggested fix. **View → Problems** (Ctrl+Shift+M) lists them all; click one to jump there |
| Code help | Hover over a name to see what it is and what to pass it (with friendly explanations for common Python and pygame functions). **F12** or Ctrl+click goes to where it's made (even inside pygame), **Alt+Left** comes back |
| Tidy my code | **Shift+Alt+F** fixes indentation, spacing and blank lines in one undoable step (your code means exactly the same afterwards). Can also run on every save (Settings → General) |
| Search & rename | **Ctrl+Shift+F** searches every file in the open folder (match case, whole words, regular expressions) with Replace all. **F2** renames a variable, function or class in every file that uses it, after showing you what will change |
| Practice | **Ctrl+Shift+L** opens 20 practice challenges (Starter, Explorer, Champion) for loops, lists, strings, functions and more. Press **Check my answer** (Ctrl+Alt+Enter) and Python Supra tests your code; Gemini can give a hint without giving the answer away |
| Pixel sprites | **Ctrl+Alt+P** opens the Pixel Sprite Editor: pencil, eraser, fill, color picker, line, box, mirror drawing, animation frames with onion skin and a live preview. Saves a PNG (frames side by side) and **Insert Code** writes the pygame / ursina code that loads it, cut into frames and scaled up sharp. Right-click a picture in the Explorer to edit it |
| Themes & fonts | **Settings → Appearance**: 26 themes with a live preview. Dark: Supra Grey, Midnight Blue, Forest Night, Ember, High Contrast, Deep Ocean, Volcano, Neon Arcade, Space Station, Royal Purple, Sakura Night, Terminal Green, Amber Terminal, Arctic Night, Chocolate, Galaxy, Slate, Retro Console, Ink and Blueprint. Light: Paper Light, Sunny Day, Mint, Lavender, Sky Blue and Peach. For code you can also pick any fixed-width font installed on your PC |
| Files | Explorer panel to open, create, rename, delete (moves to the Recycle Bin) and reveal files. Tabs, recent files, templates for pygame and ursina, save / save all |
| Run | **F5** runs the current file. While it runs, saving (Ctrl+S) restarts it with the new code (Run → Restart Program When You Save). The Output panel shows coloured output (ANSI colours too) and has an input box for `input()`. Traceback lines are clickable, the crashing line is marked in red, and a missing module gives you a one-click **Install** bar. Ctrl+F5 runs in an external terminal. There's also a Python Shell tab. A program that prints nonstop (say, an endless loop) can't fill up your PC's memory or freeze the IDE: the console keeps the newest output, says how much it skipped, and Stop (Shift+F5) ends it at once |
| Debug | **F6** starts debugging. Click left of a line number (or press **F9**) for a breakpoint; right-click it to add a condition. Step over / into / out (F10 / F11 / Shift+F11), continue (F8), pause and restart. The Debug panel shows variables (expandable), watches, the call stack and all breakpoints, and lets you evaluate expressions while paused. When your program crashes, the debugger pauses on the crash so you can inspect it. Breakpoints work while the game is running |
| Packages | One-click install for pygame-ce, pygame, ursina, numpy, Pillow and requests, plus any PyPI package. Shows what's installed, with upgrade/uninstall and **Insert import** |
| ursina | **Packages → Set Up ursina** installs Python 3.13 next to your Python when yours is too new for Panda3D, installs ursina into it, and from then on files that `import ursina` run (and autocomplete) with it automatically |
| Gemini | Paste your API key in the Gemini panel or in Settings → Gemini AI (free from https://aistudio.google.com/apikey). Chat about your code, or use **Explain**, **Fix error**, **Improve** and **Comment**. Gemini can read your files, propose changes (shown red/green, applied only when you press **Accept**), and run your program to see its output and errors. Both can be switched off in Settings → Gemini AI. **Gemini → Suggest Code As I Type** shows grey suggestions after a short pause: **Tab** accepts, **Ctrl+Right** accepts one word, Esc hides it. **Quick answers** (on by default) has Gemini think less, so simple questions come back in a few seconds; a model that is busy or slow is skipped for a while instead of being tried first every time |
| History | Every open, save and Gemini change keeps a version. **File → File History** (Ctrl+Alt+H) shows what changed and restores any version (Ctrl+Z undoes the restore) |
| Assets | Click an image or sound in the Explorer to preview it (sounds play). **Insert code** writes the line that loads it for pygame or ursina |
| Export | **File → Export as .exe** builds one .exe of your game with its images and sounds packed in, so friends can play without Python |

## Themes

![The 26 themes: 20 dark and 6 light](docs/themes.jpg)

## Python version notes

- `pygame` and `pygame-ce` both provide `import pygame`, so install only one. pygame-ce is recommended.
- Some packages lag behind the newest Python. ursina is handled for you (see above). If classic pygame won't install, use pygame-ce, or pick an older Python in **Settings → Python interpreter**.

## Where settings live

`%APPDATA%\PythonSupra\settings.json`: the interpreter choice, theme, code font and size, open files, finished challenges and your Gemini API key. Practice challenge files are saved in `Documents\Python Supra Challenges`. File history is in `%APPDATA%\PythonSupra\history`. The key is stored only on this computer and is sent only to Google's Gemini API.
