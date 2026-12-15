import tkinter as tk

from .ui.app import App


def main():
    root = tk.Tk()
    root.geometry("1440x900")
    root.minsize(1000, 640)
    app = App(root)
    try:
        root.mainloop()
    finally:
        app.stop()


if __name__ == "__main__":
    main()
