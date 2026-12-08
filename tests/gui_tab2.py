"""看一眼第二个标签页的表现。"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from rename_tool import gui  # noqa: E402

gui.messagebox.askyesno = lambda *a, **k: False
gui.messagebox.showinfo = lambda *a, **k: None

app = gui.App()
app.var_path2.set(sys.argv[1])
app.nb.select(1)
app.after(500, app._detect_repair)
app.after(30000, app.destroy)
app.mainloop()
