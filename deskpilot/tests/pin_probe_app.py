"""Tiny Tk app for tests/e2e_pins.py: a Target button at window (60,60,200,60), a big OCR label below it,
no orange anywhere. Appends one JSON line per click (button press with root coords, and the button's
own command) to the file given as argv[1]. Window opens at +100+100, 520x320."""
import json
import sys
import time
import tkinter as tk

path = sys.argv[1]


def log(**kw):
    with open(path, "a") as f:
        f.write(json.dumps({"t": round(time.monotonic() * 1000), **kw}) + "\n")


root = tk.Tk()
root.title("pin probe")
root.geometry("520x320+100+100")
root.configure(bg="white")
tk.Button(root, text="Target", font=("DejaVu Sans", 22), command=lambda: log(ev="clicked"),
          bg="#e8e8e8", activebackground="#d0d0d0").place(x=60, y=60, width=200, height=60)
tk.Label(root, text="Quantum ledger", font=("DejaVu Sans", 26), bg="white", fg="black").place(x=60, y=200)
root.bind_all("<ButtonPress>", lambda e: log(ev="press", x=e.x_root, y=e.y_root))
root.mainloop()
