"""Observable interaction and resource lifetime on the real Tk widgets."""
import gc
import weakref
from unittest import TestCase

from board_shell.ui_u_shell import open_shell
import test_ui_u_shell as shell_widgets
import test_ui_logic as main_widgets


class CurveDrawing(TestCase):
    def test_paths_preserve_disconnected_edges_loops_duplicates_and_branches(self):
        from collections import Counter
        from board_shell.ui_curve_plot import section_paths
        ring = [(0,0,1,0), (1,1,1,0), (1,1,0,1), (0,1,0,0)]
        lines = ring + [(5,5,6,6), (1,1,1,2), (5,5,6,6), (1.000001,1,10,2), (9,9,9,9)]
        lines.extend((i,20,i+1,20) for i in range(700))
        paths = section_paths(lines)
        expected = Counter(tuple(sorted((line[:2], line[2:]))) for line in lines)
        actual = Counter(tuple(sorted((a,b))) for path in paths for a,b in zip(path,path[1:]))
        self.assertEqual(actual, expected)
        self.assertTrue(all(2 <= len(path) <= 257 for path in paths))
        self.assertFalse(section_paths([]))


class ShellInteraction(TestCase):
    setUp = shell_widgets.EditorTests.setUp
    finish = shell_widgets.EditorTests.finish
    wait = shell_widgets.EditorTests.wait

    def test_curve_zoom_does_not_rebuild_other_views_or_drop_section_edges(self):
        from collections import Counter
        from unittest.mock import patch
        from board_shell.ui_curve import open_curve
        from board_shell.ui_curve_preview import paint_small
        from board_shell.ui_curve_plot import PLANE
        page = open_curve(self.app, self.app.project_root / "samples/curved/palm.stl")
        self.wait(lambda: not page.busy)
        self.assertIsNone(page.study)
        with (patch("tkinter.Canvas.winfo_width", return_value=680),
              patch("tkinter.Canvas.winfo_height", return_value=400)):
            page.set_plane("XY")
            paint_small(page)
            saved = [c.find_all() for c in page.preview_canvases]
            page.set_zoom(1.8)
            self.assertTrue(saved == [c.find_all() for c in page.preview_canvases],
                            "zooming the main view must preserve both unchanged miniatures")
            data, p = page.preview, page.px
            for cv in (page.canvas, *page.preview_canvases):
                name = cv.plane
                u, v, _ = PLANE[name]
                b = data["bounds"]
                scale = min((680 - p(36)) / (b["max"][u] - b["min"][u]),
                            (400 - p(44)) / (b["max"][v] - b["min"][v]))
                if cv is page.canvas:
                    scale *= 1.8
                def point(x, y):
                    return (340 + (x - data["center"][u]) * scale,
                            200 + p(5) + (data["center"][v] - y) * scale)
                def edge(a, b):
                    return tuple(sorted((a, b)))
                expected = Counter(edge(point(a,b), point(c,d)) for a,b,c,d in data[name])
                actual = Counter()
                items = [i for i in cv.find_all()
                         if cv.type(i) == "line" and cv.itemcget(i, "fill") == "#124b68"]
                for i in items:
                    xy = cv.coords(i)
                    points = list(zip(xy[::2], xy[1::2]))
                    actual.update(edge(a, b) for a, b in zip(points, points[1:]))
                self.assertFalse(actual - expected, "invented section edge")
                self.assertFalse(expected - actual, "missing section edge")
                self.assertLess(len(items), len(data[name]) // 2)
            page.set_plane("XZ")
            self.assertEqual({cv.plane for cv in page.preview_canvases}, {"XY", "YZ"})
        page.close()

    def test_delayed_file_read_shows_elapsed_time_and_recovers_from_error(self):
        import threading
        gate = threading.Event()
        def fail(progress):
            progress("正在等待 EDA")
            gate.wait(6)
            raise ValueError("文件不完整")
        page = open_shell(self.app)
        page.reset_source()
        page.start("read", fail)
        try:
            self.wait(lambda: "秒" in str(page.head.cget("text")) or not page.busy)
            self.assertIn("秒", str(page.head.cget("text")))
            self.assertIn("等待 EDA", str(page.status.cget("text")))
            self.assertTrue(page.export_btn.instate(["disabled"]))
        finally:
            gate.set()
            self.wait(lambda: not page.busy)
        self.assertIn("文件不完整", str(page.status.cget("text")))
        self.assertNotIn("秒", str(page.head.cget("text")))
        page.sample_buttons["控制板"].invoke()
        self.assertAlmostEqual(page.shell.outside[0], 88, places=4)

    def test_trial_rotation_keeps_tk_free_and_input_invalidates_visible_frame(self):
        from unittest.mock import patch
        import threading
        from board_shell import trial_render
        from board_shell.ui_print import open_print
        page = open_print(self.app)
        self.wait(lambda: not page.busy)
        self.assertIsNotNone(page.trial)
        calls = []
        original = trial_render.shade_mesh
        def raster(*args, **kwargs):
            calls.append(threading.current_thread())
            return original(*args, **kwargs)
        cv = page.model
        with (patch.object(cv, "winfo_width", return_value=720),
              patch.object(cv, "winfo_height", return_value=500),
              patch.object(trial_render, "shade_mesh", raster)):
            page.orient(12)
            self.wait(lambda: bool(calls) and any(cv.type(i) == "image" for i in cv.find_all()))
            self.assertNotIn(threading.main_thread(), calls)
            page.dims["thickness"].set("1.7")
            self.assertIsNone(page.trial)
            self.assertFalse(any(cv.type(i) == "image" for i in cv.find_all()))
            self.assertTrue(page.export_button.instate(["disabled"]))
        page.close()

    def test_zone_edits_revoke_the_frame_and_releasing_ends_rotation(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from board_shell.ui_service import open_service
        page = open_service(self.app)
        self.wait(lambda: not page.busy)
        page.output_parent = self.dest
        page.model_btn.invoke()
        self.wait(lambda: not page.busy)
        self.assertIsNotNone(page.job, page.status.get())
        cv = page.c3
        with (patch.object(cv, "winfo_width", return_value=600),
              patch.object(cv, "winfo_height", return_value=350)):
            page.trials_btn.invoke()
            self.wait(lambda: any(cv.type(i) == "image" for i in cv.find_all()))
            page.begin_orbit(SimpleNamespace(x=20, y=20))
            page.move_orbit(SimpleNamespace(x=130, y=60))
            self.assertTrue(cv.bind("<ButtonRelease-1>"))
            page.zcoord[0].set("10.5")
            self.assertFalse(any(cv.type(i) == "image" for i in cv.find_all()))
            self.assertIsNone(page.drag)
        page.close()

    def test_opening_the_editor_only_changes_local_button_states(self):
        from tkinter import ttk
        style = ttk.Style(self.root)
        def selection_colors():
            return tuple(style.lookup("Focus0." + name, "background")
                         for name in ("Compact.TButton", "TButton", "Nav.TButton", "Idle.TButton"))
        initial = selection_colors()
        page = open_shell(self.app)
        page.views["plan"].invoke()
        self.root.update()
        self.assertEqual(selection_colors(), initial)
        self.assertEqual(style.lookup(page.views["plan"].cget("style"), "background"), "#e1edfb")
        self.assertNotEqual(page.views["plan"].cget("style"), page.views["solid"].cget("style"))

    def test_solid_follows_input_while_mouse_is_down_without_waiting_for_png(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        page = open_shell(self.app)
        canvas = page.canvas
        with (patch.object(canvas, "winfo_width", return_value=800),
              patch.object(canvas, "winfo_height", return_value=450)):
            page.press(SimpleNamespace(x=120, y=60))
            spans = []
            # Different projected widths; mirrored poses have identical bounds.
            for x in (152, 250, 365):
                page.move(SimpleNamespace(x=x, y=105))
                self.root.update_idletasks()
                self.wait(lambda: page.paint_id is None)
                draws = [i for i in canvas.find_all() if canvas.type(i) != "text"]
                self.assertTrue(draws, "model disappeared while rotating")
                spans.append(canvas.bbox(*draws))
            self.assertEqual(len(set(spans)), 3)
            page.release(SimpleNamespace(x=x, y=105))
            self.wait(lambda: bool(canvas.find_withtag("solid")))
            self.assertEqual(len(canvas.find_all()), 1)

    def test_valid_edits_have_geometry_at_idle_and_invalid_input_hides_it(self):
        from unittest.mock import patch
        page = open_shell(self.app)
        cv = page.canvas
        with (patch.object(cv, "winfo_width", return_value=800),
              patch.object(cv, "winfo_height", return_value=450)):
            self.wait(lambda: bool(cv.find_withtag("solid")))
            for height in ("25", "30", "35"):
                page.vars["height"].set(height)
                self.root.update_idletasks()
                self.assertTrue(any(cv.type(i) != "text" for i in cv.find_all()))
                self.assertEqual(page.shell.outside[2], int(height))
            page.vars["height"].set("")
            self.root.update_idletasks()
            self.assertFalse(any(cv.type(i) != "text" for i in cv.find_all()))
            self.assertTrue(page.export_btn.instate(["disabled"]))

    def test_yaw_keeps_vertical_wall_height_at_the_same_zoom(self):
        import base64
        import threading
        import tkinter as tk
        from board_shell.ui_u_shell_plot import render
        page = open_shell(self.app)
        spans = []
        for yaw in (0, 28, 55, 90):
            data = render((page.shell, 560, 300, yaw, 0, 1), threading.Event())
            photo = tk.PhotoImage(master=self.root, data=base64.b64decode(data), format="png")
            background = photo.get(0, 0)
            # Scan the rendered image in horizontal bands. With a level
            # camera every orientation projects the same physical height.
            occupied = [y for y in range(300)
                        if any(photo.get(x, y) != background for x in range(0,560,4))]
            spans.append(max(occupied) - min(occupied) + 1)
        self.assertLessEqual(max(spans) - min(spans), 1, spans)

    def test_explicit_view_wins_over_delayed_selection(self):
        page = open_shell(self.app)
        page.sample_buttons["H3 改孔"].invoke()
        self.assertEqual(page.mode, "plan")
        page.views["solid"].invoke()
        self.root.update()
        self.assertEqual(page.mode, "solid")
        self.assertEqual(page.table.selection(), ("2",))

    def test_closed_shell_releases_editor_and_all_input_callbacks(self):
        closed = []
        for _ in range(3):
            page = open_shell(self.app)
            page.vars["height"].set("25")
            self.assertEqual(page.shell.outside[2], 25)
            closed.append(weakref.ref(page))
            page.back_button.invoke()
            self.root.update()
            del page
        gc.collect()
        self.assertEqual(sum(ref() is not None for ref in closed), 0)

    def test_back_releases_each_disposable_workspace(self):
        from board_shell.ui_bench import open_bench
        from board_shell.ui_layout import open_layout
        from board_shell.ui_print import open_print
        from board_shell.ui_service import open_service
        from board_shell.ui_curve import open_curve

        for create in (open_bench, open_layout, open_print, open_service, open_curve):
            with self.subTest(page=create.__name__):
                panel = create(self.app)
                self.wait(lambda: not getattr(panel, "busy", False))
                ref = weakref.ref(panel)
                panel.close()
                del panel
                self.root.update()
                self.assertIsNone(ref())


class DiagramInteraction(TestCase):
    setUp = main_widgets.HiddenStateTests.setUp
    install = main_widgets.HiddenStateTests.install
    compute = main_widgets.HiddenStateTests.compute

    def test_selecting_a_row_keeps_highlight_without_restyling_the_whole_app(self):
        from tkinter import ttk
        self.compute()
        tree = self.app.table
        base = tree.cget("style")
        self.root.update()
        changes = []
        self.app.canvas.bind("<<ThemeChanged>>", lambda e: changes.append(e.widget), add="+")
        tree.selection_set("0")
        self.root.update()
        self.assertEqual(self.app.selected_hole, 0)
        self.assertTrue(self.app.canvas.find_withtag("selection-ring"))
        self.assertEqual(ttk.Style(tree).lookup(tree.cget("style"), "background", ("selected",)), "#e1edfb")
        self.assertEqual(changes, [])
        self.assertEqual(tree.cget("style"), base)

    def test_render_error_replaces_loading_without_an_extra_click(self):
        import time
        from unittest.mock import patch
        self.install()
        app, cv = self.app, self.app.model_canvas
        with (patch.object(cv, "winfo_width", return_value=720),
              patch.object(cv, "winfo_height", return_value=420),
              patch("board_shell.ui_mesh.prepare_preview", side_effect=ValueError("预览测试故障"))):
            app._draw_model()
            until = time.monotonic()+3
            while not app._mesh_preview_error and time.monotonic() < until:
                app._poll_mesh_preview()
                time.sleep(.005)
            self.assertFalse(cv.find_withtag("mesh-preview-pending"))
            self.assertIn("预览测试故障", cv.itemcget("mesh-error", "text"))

    def test_rotated_cut_never_appears_on_previous_pose_and_resize_recenters(self):
        from unittest.mock import patch
        import time
        self.compute()
        app = self.app
        cv = app.model_canvas
        with (patch.object(cv, "winfo_width", return_value=800) as width,
              patch.object(cv, "winfo_height", return_value=360)):
            app._draw_model()
            until = time.monotonic()+4
            while not cv.find_withtag("mesh-solid") and time.monotonic() < until:
                app._poll_mesh_preview()
                time.sleep(.005)
            self.assertTrue(cv.find_withtag("mesh-solid"))
            old = cv.coords("mesh-solid")
            previous = cv.coords("mesh-section")
            app.rotate_model_button.invoke()
            self.assertNotEqual(previous, cv.coords("mesh-section"))
            self.assertFalse([i for i in cv.find_all() if cv.type(i) == "image"],
                             "old model must never be combined with a new plane")
            for _ in range(3):
                app.rotate_model_button.invoke()
            width.return_value = 1000
            app._draw_model()
            self.assertEqual(cv.coords("mesh-solid"), [old[0] + 100, old[1]])
            self.assertAlmostEqual(cv.coords("mesh-section")[0], previous[0] + 100)

    def test_zoom_and_section_redraw_do_not_accumulate_commands(self):
        self.compute()
        app = self.app
        app.model_mode.set("section")
        self.root.update()

        def commands():
            return len(self.root.tk.splitlist(self.root.tk.call("info", "commands")))

        baseline = commands()
        for _ in range(40):
            app._zoom_view(1.2)
            app._zoom_view(1 / 1.2)
            app._draw_model()
        self.root.update()
        self.assertTrue(app.canvas.tag_bind("hole-0", "<Button-1>"))
        self.assertTrue(app.model_canvas.tag_bind("section-source-0", "<Button-1>"))
        self.assertLessEqual(commands() - baseline, 3)
