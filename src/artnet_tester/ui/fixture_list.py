"""Patch list: the fixtures in the show and the current selection."""

import tkinter as tk
from tkinter import ttk


class FixtureList(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=4)
        self.app = app

        buttons = ttk.Frame(self)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="+ Add", command=app.add_fixtures).pack(side="left")
        ttk.Button(buttons, text="GDTF...", command=app.import_gdtf).pack(side="left", padx=2)
        ttk.Button(buttons, text="New Type", command=app.new_type).pack(side="left")

        columns = ("name", "type", "address")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="extended")
        for col, text, width, anchor in (
            ("name", "Name", 110, "w"),
            ("type", "Type", 150, "w"),
            ("address", "U.Addr", 70, "center"),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col != "address"))
        self.tree.tag_configure("conflict", foreground="red")
        ybar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ybar.set)
        ybar.pack(side="right", fill="y", pady=4)
        self.tree.pack(fill="both", expand=True, pady=4)

        self.tree.bind("<<TreeviewSelect>>", self._tree_selected)
        self.tree.bind("<Double-1>", lambda _: app.edit_fixture())
        self.tree.bind("<Delete>", lambda _: app.delete_fixtures())
        self.tree.bind("<Control-a>", lambda _: (self.select_all(), "break")[1])

        self.menu = tk.Menu(self.tree, tearoff=False)
        self.menu.add_command(label="Edit...", command=app.edit_fixture)
        self.menu.add_command(label="Delete", command=app.delete_fixtures)
        self.menu.add_separator()
        self.menu.add_command(label="Select Same Type", command=self.select_same_type)
        self.menu.add_command(label="Select All", command=self.select_all)
        self.tree.bind("<Button-3>", self._popup)

    def _popup(self, event):
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
        self.menu.tk_popup(event.x_root, event.y_root)

    # ----- contents -----

    def _tree_selected(self, _=None):
        fixtures = self.selected()
        if set(fixtures) == set(self.app.selected_fixtures()):
            return  # same fixtures (possibly with cells chosen in the preview)
        self.app.set_selection([(f, None) for f in fixtures], source="list")

    def refresh(self):
        selected = set(self.app.selected_fixtures())
        self.tree.delete(*self.tree.get_children())
        conflicts = self.app.conflicting_fixtures()
        to_select = []
        for index, fixture in enumerate(self.app.fixtures):
            iid = str(index)
            self.tree.insert(
                "", "end", iid=iid,
                values=(
                    fixture.name,
                    fixture.fixture_type.type_id,
                    f"{fixture.universe}.{fixture.address}-{fixture.end_address}",
                ),
                tags=("conflict",) if fixture in conflicts else (),
            )
            if fixture in selected:
                to_select.append(iid)
        self.tree.selection_set(to_select)

    # ----- selection -----

    def selected(self):
        result = []
        for iid in self.tree.selection():
            index = int(iid)
            if index < len(self.app.fixtures):
                result.append(self.app.fixtures[index])
        return result

    def show_selection(self, fixtures):
        """Reflect the app's selection in the tree (without re-selecting)."""
        index = {f: i for i, f in enumerate(self.app.fixtures)}
        iids = [str(index[f]) for f in fixtures if f in index]
        if set(iids) != set(self.tree.selection()):
            self.tree.selection_set(iids)
        if iids:
            self.tree.see(iids[0])

    def _select_indexes(self, indexes):
        fixtures = [self.app.fixtures[i] for i in indexes if i < len(self.app.fixtures)]
        self.app.set_selection([(f, None) for f in fixtures])

    def step(self, delta):
        """Console style Next/Prev: move a single selection through the patch."""
        count = len(self.app.fixtures)
        if not count:
            return
        current = [self.app.fixtures.index(f) for f in self.app.selected_fixtures()]
        if len(current) == 1:
            index = (current[0] + delta) % count
        else:
            index = 0 if delta > 0 else count - 1
        self._select_indexes([index])

    def select_all(self):
        self._select_indexes(range(len(self.app.fixtures)))

    def clear(self):
        self.app.set_selection([])

    def select_same_type(self):
        types = {f.fixture_type for f in self.app.selected_fixtures()}
        self._select_indexes(
            [i for i, f in enumerate(self.app.fixtures) if f.fixture_type in types])
