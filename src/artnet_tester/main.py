import tkinter as tk

from .ui.app import App


def main():
    root = tk.Tk()
    root.geometry("1280x760")
    app = App(root)
    try:
        root.mainloop()
    finally:
        app.stop()


if __name__ == "__main__":
    main()
