"""Tiny Tk app for tests/e2e_sandbox.py's wait checks; logs JSON lines {"t": monotonic ms, "ev": ...}.
A small square blinks forever (a caret/spinner: until="stable" must not wait on it). Keys:
l = "load": a big area repaints every 40 ms for 800 ms, then stops (ev "loaded")
x = after 1 s, show the text "arrived" (ev "arrived")
t = after 1 s, set the title to "anim done" (ev "titled")"""
import json
import time
import tkinter as tk


def log(**kw):
    print(json.dumps({"t": round(time.monotonic() * 1000), **kw}), flush=True)


root = tk.Tk()
root.title("anim app")
root.geometry("500x300+60+60")
canvas = tk.Canvas(root, width=500, height=200, bg="white", highlightthickness=0)
canvas.pack()
big = canvas.create_rectangle(20, 20, 480, 180, fill="white", outline="")
dot = canvas.create_rectangle(470, 5, 480, 15, fill="black", outline="")
label = tk.Label(root, text="", font=("DejaVu Sans", 22), bg="white")
label.pack(fill="both", expand=True)


def blink(on=[True]):
    on[0] = not on[0]
    canvas.itemconfig(dot, fill="black" if on[0] else "white")
    root.after(250, blink)


def load(left=20):
    canvas.itemconfig(big, fill=("#3060c0", "#c06030")[left % 2] if left else "white")
    if left:
        root.after(40, load, left - 1)
    else:
        log(ev="loaded")


def arrive():
    label.config(text="arrived")
    root.update_idletasks()
    log(ev="arrived")


def titled():
    root.title("anim done")
    log(ev="titled")


root.bind("l", lambda e: load())
root.bind("x", lambda e: root.after(1000, arrive))
root.bind("t", lambda e: root.after(1000, titled))
root.after(100, lambda: (log(ev="up"), blink()))
root.mainloop()
