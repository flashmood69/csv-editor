import pandas as pd
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pandastable import Table
from pandastable.headers import ColumnHeader
from deep_translator import GoogleTranslator
import threading
import time
import warnings
import re
import os
import sys

warnings.filterwarnings("ignore", message="The copy keyword is deprecated")


class Command:
    def undo(self, table):
        raise NotImplementedError

    def redo(self, table):
        raise NotImplementedError

    def merge(self, other):
        return False

    @property
    def description(self):
        raise NotImplementedError


class CommandManager:
    def __init__(self, table):
        self.table = table
        self.undo_stack = []
        self.redo_stack = []
        self._last_cmd_time = {}
        self._merge_window = 2.0
        # Ensure menu items reflect the initial state
        self._update_menu()

    def _can_merge(self, cmd):
        if not self.undo_stack:
            return False
        last = self.undo_stack[-1]
        ts = time.time()
        can = (
            last.__class__ is cmd.__class__
            and last.merge(cmd)
            and self._last_cmd_time.get(id(last), 0) + self._merge_window >= ts
        )
        self._last_cmd_time[id(cmd)] = ts
        return can

    def execute(self, cmd):
        if self._can_merge(cmd):
            self.undo_stack[-1].merge(cmd)
            return
        cmd.redo(self.table)
        self.undo_stack.append(cmd)
        self.redo_stack.clear()

    def undo(self):
        if not self.undo_stack:
            return
        cmd = self.undo_stack.pop()
        cmd.undo(self.table)
        self.redo_stack.append(cmd)
        self._update_menu()

    def redo(self):
        if not self.redo_stack:
            return
        cmd = self.redo_stack.pop()
        cmd.redo(self.table)
        self.undo_stack.append(cmd)
        self._update_menu()

    def _update_menu(self):
        if hasattr(self.table, '_editor') and hasattr(self.table._editor, 'editmenu'):
            m = self.table._editor.editmenu
            m.entryconfig("Undo", state=tk.NORMAL if self.undo_stack else tk.DISABLED)
            m.entryconfig("Redo", state=tk.NORMAL if self.redo_stack else tk.DISABLED)


class CellEditCommand(Command):
    def __init__(self, row, col, old_value, new_value):
        self.row = row
        self.col = col
        self.old_value = old_value
        self.new_value = new_value
        self._merged_new = new_value

    def undo(self, table):
        df = table.model.df
        df.iloc[self.row, self.col] = self.old_value
        table.redraw()

    def redo(self, table):
        df = table.model.df
        df.iloc[self.row, self.col] = self._merged_new
        table.redraw()

    def merge(self, other):
        if isinstance(other, CellEditCommand) and other.row == self.row and other.col == self.col:
            self._merged_new = other.new_value
            return True
        return False

    @property
    def description(self):
        return f"Edit cell ({self.row}, {self.col})"


class AddRowsCommand(Command):
    def __init__(self, count):
        self.count = count
        self.df_state = None

    def undo(self, table):
        df = table.model.df
        for _ in range(self.count):
            table.deleteRow(ask=False)
        table.redraw()

    def redo(self, table):
        if self.df_state is not None:
            added = table.model.df.iloc[len(table.model.df) - self.count:]
        table.addRows(self.count)
        table.redraw()

    @property
    def description(self):
        return f"Add {self.count} row(s)"


class DeleteRowsCommand(Command):
    def __init__(self, rows_data):
        self.rows_data = rows_data
        self.row_indices = [r[0] for r in rows_data]

    def undo(self, table):
        df = table.model.df
        for idx in reversed(self.row_indices):
            new_row = pd.Series({col: self.rows_data[self.row_indices.index(idx)][1][col] for col in df.columns}, name=idx)
            df = pd.concat([df.iloc[:idx], new_row.to_frame().T, df.iloc[idx:]], ignore_index=False)
        table.model.df = df
        table.redraw()

    def redo(self, table):
        df = table.model.df
        for idx in reversed(sorted(self.row_indices)):
            df = pd.concat([df.iloc[:idx], df.iloc[idx + 1:]], ignore_index=False)
        df = df.reset_index(drop=True)
        table.model.df = df
        table.redraw()

    @property
    def description(self):
        return f"Delete {len(self.row_indices)} row(s)"


class AddColumnCommand(Command):
    def __init__(self, col_name):
        self.col_name = col_name

    def undo(self, table):
        if self.col_name in table.model.df.columns:
            table.model.df.drop(columns=[self.col_name], inplace=True)
        table.redraw()

    def redo(self, table):
        if self.col_name not in table.model.df.columns:
            table.model.df[self.col_name] = ""
        table.redraw()

    @property
    def description(self):
        return f"Add column '{self.col_name}'"


class DeleteColumnCommand(Command):
    def __init__(self, col_name, col_data):
        self.col_name = col_name
        self.col_data = col_data

    def undo(self, table):
        table.model.df.insert(self._col_idx, self.col_name, self.col_data)
        table.redraw()

    def redo(self, table):
        self._col_idx = list(table.model.df.columns).index(self.col_name)
        table.model.df.drop(columns=[self.col_name], inplace=True)
        table.redraw()

    @property
    def description(self):
        return f"Delete column '{self.col_name}'"


class ClearTableCommand(Command):
    def __init__(self, old_df):
        self.old_df = old_df

    def undo(self, table):
        table.model.df = self.old_df.copy()
        table.redraw()

    def redo(self, table):
        table.clearTable()

    @property
    def description(self):
        return "Clear table"


class TranslationDialog(tk.Toplevel):
    def __init__(self, parent, languages, default_context=""):
        super().__init__(parent)
        self.title("Translate Column")
        self.languages = sorted(languages)
        self.result = None

        self.geometry("420x250")
        self.resizable(False, False)

        main_frame = ttk.Frame(self, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main_frame, text="Source Language:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.src_lang = ttk.Combobox(main_frame, values=["auto"] + self.languages)
        self.src_lang.set("auto")
        self.src_lang.grid(row=0, column=1, sticky=tk.EW, pady=5)

        ttk.Label(main_frame, text="Target Language:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.tgt_lang = ttk.Combobox(main_frame, values=self.languages)
        if "english" in self.languages:
            self.tgt_lang.set("english")
        else:
            self.tgt_lang.set(self.languages[0])
        self.tgt_lang.grid(row=1, column=1, sticky=tk.EW, pady=5)

        ttk.Label(main_frame, text="Context:").grid(row=2, column=0, sticky=tk.W, pady=5)
        self.context_entry = ttk.Entry(main_frame)
        self.context_entry.insert(0, default_context)
        self.context_entry.grid(row=2, column=1, sticky=tk.EW, pady=5)

        ttk.Label(main_frame, text="Separator:").grid(row=3, column=0, sticky=tk.W, pady=5)
        self.separator_entry = ttk.Entry(main_frame)
        self.separator_entry.insert(0, "§")
        self.separator_entry.grid(row=3, column=1, sticky=tk.EW, pady=5)

        main_frame.columnconfigure(1, weight=1)

        btn_frame = ttk.Frame(main_frame)
        btn_frame.grid(row=4, column=0, columnspan=2, pady=20)

        ttk.Button(btn_frame, text="Translate", command=self.on_translate).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Cancel", command=self.destroy).pack(side=tk.LEFT, padx=5)

        self.transient(parent)
        self.grab_set()
        self.wait_window()

    def on_translate(self):
        src_lang = self.src_lang.get().strip()
        tgt_lang = self.tgt_lang.get().strip()
        context_text = self.context_entry.get().strip()
        separator = self.separator_entry.get()

        if not src_lang or not tgt_lang:
            messagebox.showwarning("Invalid Input", "Please select source and target languages.")
            return
        if not separator:
            messagebox.showwarning("Invalid Input", "Separator cannot be empty.")
            return

        self.result = (src_lang, tgt_lang, context_text, separator)
        self.destroy()


class SearchReplaceDialog(tk.Toplevel):
    def __init__(self, parent, table):
        super().__init__(parent)
        self.table = table
        self.title("Search and Replace")
        self.geometry("500x230")
        self.resizable(False, False)

        self.search_matches = []
        self.current_match_idx = -1
        self.search_col = -1

        main_frame = ttk.Frame(self, padding="15")
        main_frame.pack(fill=tk.BOTH, expand=True)

        search_frame = ttk.Frame(main_frame)
        search_frame.pack(fill=tk.X, pady=5)
        ttk.Label(search_frame, text="Find:").pack(side=tk.LEFT)
        self.search_entry = ttk.Entry(search_frame, width=30)
        self.search_entry.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)

        replace_frame = ttk.Frame(main_frame)
        replace_frame.pack(fill=tk.X, pady=5)
        ttk.Label(replace_frame, text="Replace:").pack(side=tk.LEFT)
        self.replace_entry = ttk.Entry(replace_frame, width=30)
        self.replace_entry.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)

        options_frame = ttk.Frame(main_frame)
        options_frame.pack(fill=tk.X, pady=5)
        self.case_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Case sensitive", variable=self.case_var).pack(side=tk.LEFT, padx=5)
        self.regex_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Regex", variable=self.regex_var).pack(side=tk.LEFT, padx=5)

        status_frame = ttk.Frame(main_frame)
        status_frame.pack(fill=tk.X, pady=5)
        self.match_label = ttk.Label(status_frame, text="No matches")
        self.match_label.pack(side=tk.LEFT, padx=5)

        nav_frame = ttk.Frame(main_frame)
        nav_frame.pack(fill=tk.X, pady=5)
        ttk.Button(nav_frame, text="Previous", command=self.prev_match).pack(side=tk.LEFT, padx=2)
        ttk.Button(nav_frame, text="Next", command=self.next_match).pack(side=tk.LEFT, padx=2)

        btn_frame = ttk.Frame(main_frame)
        btn_frame.pack(fill=tk.X, pady=10)
        ttk.Button(btn_frame, text="Find All", command=self.find_all).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Replace", command=self.replace_current).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Replace All", command=self.replace_all).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Close", command=self.close).pack(side=tk.RIGHT, padx=5)

        self.transient(parent)
        self.grab_set()

        self.search_entry.bind('<Return>', lambda e: self.next_match())
        try:
            self.search_entry.bind('<KP_Enter>', lambda e: self.next_match())
        except tk.TclError:
            pass

    def get_search_pattern(self):
        search_text = self.search_entry.get()
        if not search_text:
            return None, "Enter search text"
        if self.regex_var.get():
            flags = 0 if self.case_var.get() else re.IGNORECASE
            try:
                pattern = re.compile(search_text, flags)
            except re.error as e:
                return None, f"Invalid regex: {e}"
        else:
            if self.case_var.get():
                pattern = re.compile(re.escape(search_text))
            else:
                pattern = re.compile(re.escape(search_text), re.IGNORECASE)
        return pattern, None

    def find_all(self):
        pattern, error = self.get_search_pattern()
        if error:
            self.match_label.config(text=error)
            return
        self.search_matches = []
        self.current_match_idx = -1
        df = self.table.model.df
        for col_idx, col_name in enumerate(df.columns):
            for row_idx, value in enumerate(df[col_name]):
                if pd.isna(value):
                    continue
                cell_str = str(value)
                if pattern.search(cell_str):
                    self.search_matches.append((row_idx, col_idx))
        if self.search_matches:
            self.current_match_idx = 0
            self.goto_match()
            self.match_label.config(text=f"Found {len(self.search_matches)} match(es)")
        else:
            self.match_label.config(text="No matches")
        self.update_highlight()

    def goto_match(self):
        if 0 <= self.current_match_idx < len(self.search_matches):
            row, col = self.search_matches[self.current_match_idx]
            self.table.setSelectedRow(row)
            self.table.setSelectedCol(col)
            self.table.redraw()

    def next_match(self):
        if not self.search_matches:
            self.find_all()
            return
        self.current_match_idx = (self.current_match_idx + 1) % len(self.search_matches)
        self.goto_match()
        self.match_label.config(text=f"Match {self.current_match_idx + 1} of {len(self.search_matches)}")

    def prev_match(self):
        if not self.search_matches:
            self.find_all()
            return
        self.current_match_idx = (self.current_match_idx - 1) % len(self.search_matches)
        self.goto_match()
        self.match_label.config(text=f"Match {self.current_match_idx + 1} of {len(self.search_matches)}")

    def update_highlight(self):
        self.table.resetColors()
        if self.search_matches and hasattr(self.table, 'setColorByMask'):
            highlight_color = 'lightblue'
            df = self.table.model.df
            col_to_rows = {}
            for row, col in self.search_matches:
                col_to_rows.setdefault(col, set()).add(row)
            for col, rows in col_to_rows.items():
                mask = pd.Series(False, index=df.index)
                for r in rows:
                    if r in mask.index:
                        mask.iloc[r] = True
                self.table.setColorByMask(col, mask, highlight_color)
            self.table.colorRows()
        self.table.redraw()

    def replace_current(self):
        if self.current_match_idx < 0:
            return
        replace_text = self.replace_entry.get()
        row, col = self.search_matches[self.current_match_idx]
        old_value = self.table.model.df.iloc[row, col]
        new_value = re.sub(self.get_search_pattern()[0], replace_text, str(old_value))
        self.table.model.df.iloc[row, col] = new_value
        self.table.redraw()
        self.search_matches.pop(self.current_match_idx)
        if self.search_matches:
            if self.current_match_idx >= len(self.search_matches):
                self.current_match_idx = 0
            self.goto_match()
            self.match_label.config(text=f"Match {self.current_match_idx + 1} of {len(self.search_matches)}")
        else:
            self.current_match_idx = -1
            self.match_label.config(text="No more matches")
        self.update_highlight()
        self.table.table_modified_callback()

    def replace_all(self):
        pattern, error = self.get_search_pattern()
        if error:
            return
        replace_text = self.replace_entry.get()
        df = self.table.model.df
        changes = 0
        for col_idx, col_name in enumerate(df.columns):
            for row_idx, value in enumerate(df[col_name]):
                if pd.isna(value):
                    continue
                cell_str = str(value)
                new_str, count = pattern.subn(replace_text, cell_str)
                if count > 0:
                    df.iloc[row_idx, col_idx] = new_str
                    changes += count
        self.table.redraw()
        self.search_matches = []
        self.current_match_idx = -1
        self.match_label.config(text=f"Replaced {changes} occurrence(s)")
        self.update_highlight()
        self.table.table_modified_callback()

    def close(self):
        self.table.resetColors()
        self.table.redraw()
        self.destroy()


class TrackedTable(Table):
    def __init__(self, parent=None, table_modified_callback=None, **kwargs):
        super().__init__(parent, **kwargs)
        self.changes = []
        self._editor = None
        self._undo_manager = CommandManager(self)
        self.bind('<ButtonRelease-3>', self.handle_right_click)
        self.table_modified_callback = table_modified_callback
        self.patch_header_menu()

    def patch_header_menu(self):
        """Monkeypatch ColumnHeader.popupMenu and Table.popupMenu to include Translate Column"""
        if hasattr(ColumnHeader, '_patched'):
            return
        
        # Patch for ColumnHeader
        original_header_popupMenu = ColumnHeader.popupMenu

        def new_header_popupMenu(header_self, event, *args, **kwargs):
            original_post = tk.Menu.post
            def patched_post(menu_instance, x, y):
                if hasattr(header_self.table, 'translate_column'):
                    menu_instance.add_separator()
                    menu_instance.add_command(label="Translate Column", command=header_self.table.translate_column)
                original_post(menu_instance, x, y)
            tk.Menu.post = patched_post
            try:
                popupmenu = original_header_popupMenu(header_self, event, *args, **kwargs)
            finally:
                tk.Menu.post = original_post
            return popupmenu

        ColumnHeader.popupMenu = new_header_popupMenu
        
        # Also patch for the Table itself (right-clicking on cells)
        original_table_popupMenu = Table.popupMenu
        def new_table_popupMenu(table_self, event, *args, **kwargs):
            original_post = tk.Menu.post
            def patched_post(menu_instance, x, y):
                if hasattr(table_self, 'translate_column'):
                    menu_instance.add_separator()
                    menu_instance.add_command(label="Translate Column", command=table_self.translate_column)
                original_post(menu_instance, x, y)
            tk.Menu.post = patched_post
            try:
                popupmenu = original_table_popupMenu(table_self, event, *args, **kwargs)
            finally:
                tk.Menu.post = original_post
            return popupmenu
            
        Table.popupMenu = new_table_popupMenu
        ColumnHeader._patched = True

    def translate_column(self):
        col_idx = self.currentcol
        col_name = self.model.df.columns[col_idx]
        
        # Get supported languages
        try:
            languages = GoogleTranslator().get_supported_languages()
        except Exception as e:
            messagebox.showerror("Error", f"Failed to fetch supported languages: {str(e)}")
            return

        dialog = TranslationDialog(self.parentframe, languages, default_context=str(col_name))
        if not dialog.result:
            return

        src_lang, tgt_lang, context_text, separator = dialog.result
        
        # Create progress window
        progress_win = tk.Toplevel(self.parentframe)
        progress_win.title("Translating...")
        progress_win.geometry("300x100")
        progress_win.transient(self.parentframe)
        progress_win.grab_set()
        
        progress_label = ttk.Label(progress_win, text=f"Translating column '{col_name}'...")
        progress_label.pack(pady=10)
        
        progress_bar = ttk.Progressbar(progress_win, mode='determinate', length=250)
        progress_bar.pack(pady=10)

        def build_prompt_value(value):
            if context_text:
                return f"{context_text}{separator}{value}"
            return value

        def strip_context_marker(translated_value):
            if separator in translated_value:
                return translated_value.split(separator, 1)[1].strip()
            return translated_value.strip()
        
        def run_translation():
            try:
                df = self.model.df
                raw_values = ["" if pd.isna(v) else str(v) for v in df[col_name].tolist()]
                unique_raw_values = list(dict.fromkeys(raw_values))
                data_to_translate = [build_prompt_value(v) for v in unique_raw_values]
                total = len(data_to_translate)
                translated_map = {}
                batch_size = 50
                translator = GoogleTranslator(source=src_lang, target=tgt_lang)

                def translate_batch_with_backoff(batch):
                    delay = 1.0
                    for _ in range(6):
                        try:
                            return translator.translate_batch(batch)
                        except Exception:
                            time.sleep(delay)
                            delay = min(32.0, delay * 2)
                    raise Exception("Batch translation failed after retries")

                def translate_item_with_backoff(item):
                    delay = 1.0
                    for _ in range(6):
                        try:
                            return translator.translate(item)
                        except Exception:
                            time.sleep(delay)
                            delay = min(32.0, delay * 2)
                    raise Exception("Item translation failed after retries")

                i = 0
                while i < total:
                    batch_unique_values = unique_raw_values[i:i+batch_size]
                    batch = data_to_translate[i:i+batch_size]
                    try:
                        translated_batch = translate_batch_with_backoff(batch)
                        cleaned_batch = [strip_context_marker(str(x)) for x in translated_batch]
                        for raw_value, translated_value in zip(batch_unique_values, cleaned_batch):
                            translated_map[raw_value] = translated_value
                        progress = min(100, (i + len(batch)) / total * 100)
                        self.parentframe.after(0, lambda p=progress: progress_bar.configure(value=p))
                        time.sleep(0.2)
                        i += len(batch)
                    except Exception:
                        if batch_size > 1:
                            batch_size = max(1, batch_size // 2)
                        else:
                            for raw_value, item in zip(batch_unique_values, batch):
                                translated_item = translate_item_with_backoff(item)
                                translated_map[raw_value] = strip_context_marker(str(translated_item))
                                progress = min(100, (i + 1) / total * 100)
                                self.parentframe.after(0, lambda p=progress: progress_bar.configure(value=p))
                                time.sleep(0.2)
                                i += 1

                translated_data = [translated_map.get(value, value) for value in raw_values]
                self.parentframe.after(0, lambda: finalize_translation(translated_data))
            except Exception as e:
                self.parentframe.after(0, lambda: messagebox.showerror("Translation Error", f"An error occurred: {str(e)}"))
            finally:
                self.parentframe.after(0, progress_win.destroy)

        def finalize_translation(translated_data):
            new_col_name = f"{col_name}_{tgt_lang}"
            # Ensure unique column name
            suffix = 1
            original_new_col_name = new_col_name
            while new_col_name in self.model.df.columns:
                new_col_name = f"{original_new_col_name}_{suffix}"
                suffix += 1
            
            # Insert adjacent to original
            self.model.df.insert(col_idx + 1, new_col_name, translated_data)
            
            self.changes.append(f"Translated column '{col_name}' to '{new_col_name}' ({tgt_lang})")
            self.print_changes()
            self.tableChanged()
            self.redraw()
            messagebox.showinfo("Success", f"Column '{col_name}' translated to '{new_col_name}'")

        threading.Thread(target=run_translation, daemon=True).start()

    def handle_right_click(self, event):
        row = self.get_row_clicked(event)
        self.setSelectedRow(row)
        super().handle_right_click(event)

    def addRows(self, num=None):
        old_row_count = len(self.model.df)
        super().addRows(num)
        new_row_count = len(self.model.df)
        if new_row_count > old_row_count:
            added = new_row_count - old_row_count
            cmd = AddRowsCommand(added)
            self._undo_manager.execute(cmd)
            self.changes.append(f"Added {added} row(s)")
            self.print_changes()

    def addRow(self, **kwargs):
        old_row_count = len(self.model.df)
        super().addRow(**kwargs)
        new_row_count = len(self.model.df)
        if new_row_count > old_row_count:
            cmd = AddRowsCommand(1)
            self._undo_manager.execute(cmd)
            self.changes.append("Added row")
            self.print_changes()

    def deleteRow(self, ask=False):
        row = self.getSelectedRow()
        if row is None or row < 0:
            if ask:
                return
            row = len(self.model.df) - 1
        row_data = self.model.df.iloc[row].to_dict()
        old_row_count = len(self.model.df)
        super().deleteRow(ask=ask)
        new_row_count = len(self.model.df)
        if new_row_count < old_row_count:
            cmd = DeleteRowsCommand([(row, row_data)])
            self._undo_manager.execute(cmd)
            self.changes.append(f"Deleted 1 row(s)")
            self.print_changes()

    def addColumn(self, newname=None):
        old_cols = list(self.model.df.columns)
        super().addColumn(newname=newname)
        new_cols = list(self.model.df.columns)
        if len(new_cols) > len(old_cols):
            added = set(new_cols) - set(old_cols)
            for col in added:
                cmd = AddColumnCommand(col)
                self._undo_manager.execute(cmd)
                self.changes.append(f"Added column: '{col}'")
            self.print_changes()

    def deleteColumn(self, ask=True):
        col_idx = self.currentcol
        if col_idx < 0 or col_idx >= len(self.model.df.columns):
            col_idx = len(self.model.df.columns) - 1
        col_name = self.model.df.columns[col_idx]
        col_data = self.model.df[col_name].tolist()
        old_cols = list(self.model.df.columns)
        super().deleteColumn(ask=ask)
        new_cols = list(self.model.df.columns)
        if len(new_cols) < len(old_cols):
            cmd = DeleteColumnCommand(col_name, col_data)
            self._undo_manager.execute(cmd)
            self.changes.append(f"Deleted column: '{col_name}'")
            self.print_changes()

    def importCSV(self, filename=None, dialog=False):
        super().importCSV(filename=filename, dialog=dialog)
        self.changes.append("Imported CSV via table toolbar")
        self.print_changes()

    def clearTable(self):
        old_df = self.model.df.copy()
        super().clearTable()
        cmd = ClearTableCommand(old_df)
        self._undo_manager.execute(cmd)
        self.changes.append("Cleared table")
        self.print_changes()

    def handleCellEntry(self, row, col):
        old_value = self.model.df.iloc[row, col]
        super().handleCellEntry(row, col)
        new_value = self.model.df.iloc[row, col]
        if old_value != new_value:
            column_name = self.model.df.columns[col]
            cmd = CellEditCommand(row, col, old_value, new_value)
            self._undo_manager.execute(cmd)
            self.changes.append(f"Changed value in row {row}, column '{column_name}': {old_value} -> {new_value}")
            self.print_changes()

    def undo(self, event=None):
        self._undo_manager.undo()

    def redo(self, event=None):
        self._undo_manager.redo()

    def print_changes(self):
        print("Changes:")
        for change in self.changes:
            print(change)
        print("------------------------")
        if self.table_modified_callback:
            self.table_modified_callback()




class CsvEditor:
    def __init__(self, root):
        self.root = root

        self.app_name = "CSV Editor"
        self.app_version = "1.0.0"

        self.file_path = None
        self.main_frame = None
        self.is_modified = False

        self.root.geometry("800x600")
        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)

        self.create_status_bar()
        self.create_menu()
        self.update_title()

        self.root.bind('<Control-n>', lambda e: self.new_file())
        self.root.bind('<Control-o>', lambda e: self.open_file())
        self.root.bind('<Control-s>', lambda e: self.save_file())
        self.root.bind('<Control-Shift-S>', lambda e: self.save_file_as())
        self.root.bind('<Control-q>', lambda e: self.on_exit())
        self.root.bind('<Control-z>', lambda e: self.undo())
        self.root.bind('<Control-y>', lambda e: self.redo())
        self.root.bind('<Control-f>', lambda e: self.open_search_replace())

        self.df = pd.DataFrame({'A': [''], 'B': [''], 'C': ['']})
        self.show_table()


    def create_menu(self):
        menubar = tk.Menu(self.root)

        # Add File menu
        filemenu = tk.Menu(menubar, tearoff=0)
        filemenu.add_command(label="New", command=self.new_file, accelerator="Ctrl+N")
        filemenu.add_command(label="Open", command=self.open_file, accelerator="Ctrl+O")
        filemenu.add_command(label="Save", command=self.save_file, state=tk.DISABLED, accelerator="Ctrl+S")
        filemenu.add_command(label="Save As", command=self.save_file_as, state=tk.DISABLED, accelerator="Ctrl+Shift+S")
        filemenu.add_command(label="Export As...", command=self.export_as)
        filemenu.add_separator()
        filemenu.add_command(label="Exit", command=self.on_exit, accelerator="Ctrl+Q")
        menubar.add_cascade(label="File", menu=filemenu)

        # Add Edit menu
        editmenu = tk.Menu(menubar, tearoff=0)
        editmenu.add_command(label="Undo", command=self.undo, accelerator="Ctrl+Z", state=tk.DISABLED)
        editmenu.add_command(label="Redo", command=self.redo, accelerator="Ctrl+Y", state=tk.DISABLED)
        editmenu.add_separator()
        editmenu.add_command(label="Search & Replace", command=self.open_search_replace, accelerator="Ctrl+F")
        menubar.add_cascade(label="Edit", menu=editmenu)

        # Add Help menu
        helpmenu = tk.Menu(menubar, tearoff=0)
        helpmenu.add_command(label="About", command=self.show_about)
        menubar.add_cascade(label="Help", menu=helpmenu)

        self.root.config(menu=menubar)
        self.filemenu = filemenu
        self.editmenu = editmenu

    def create_status_bar(self):
        self.status_var = tk.StringVar()
        self.status_bar = tk.Label(self.root, textvariable=self.status_var, bd=1, relief=tk.SUNKEN, anchor=tk.W)
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)
        self.update_status("Ready")

    def update_status(self, message):
        self.status_var.set(message)

    # Define the show_about function
    def show_about(self):
        # Assuming the app version is stored in self.version
        tk.messagebox.showinfo("About", f"App Version: {self.app_version}")


    def update_title(self):
        title = self.app_name
        if not self.file_path is None:
            title += f" - {self.file_path}"
    
        if self.is_modified:
            title += " *"
            self.update_status("Unsaved changes")
        else:
            self.update_status("Ready")

        self.root.title(title)
        self.update_menu_states()

    def update_menu_states(self):
        if hasattr(self, 'filemenu'):
            # Save As should always be enabled if there is data
            self.filemenu.entryconfig("Save As", state=tk.NORMAL)
            # Save should be enabled if there are unsaved changes
            self.filemenu.entryconfig("Save", state=tk.NORMAL if self.is_modified else tk.DISABLED)

    def new_file(self, event=None):
        if self.is_modified:
            if not self.ask_save_changes():
                return
        self.file_path = None
        self.df = pd.DataFrame({'A': [''], 'B': [''], 'C': ['']})
        self.show_table()
        self.is_modified = False
        self.update_title()

    def open_file(self, event=None):
        old_file_path = self.file_path
        try:
            if self.is_modified:
                if not self.ask_save_changes():
                    return
            file_path = filedialog.askopenfilename(filetypes=(("CSV Files", "*.csv"),))
            if not file_path:
                return
            self.file_path = file_path
            encodings = [None, "utf-8-sig", "cp1252", "latin1", "iso-8859-1"]
            last_error = None
            for enc in encodings:
                try:
                    if enc is None:
                        df = pd.read_csv(self.file_path)
                    else:
                        df = pd.read_csv(self.file_path, encoding=enc)
                    self.df = df
                    break
                except UnicodeDecodeError as e:
                    last_error = e
                    continue
            else:
                raise last_error or Exception("Failed to decode file with common encodings")

            self.show_table()
            self.is_modified = False
            self.update_title()
            self.update_status(f"Opened {self.file_path}")
        except Exception as e:
            self.file_path = old_file_path
            messagebox.showerror("Error", f"An error occurred while reading the file: {str(e)}")
        

    def save_file(self, event=None):
        if self.file_path is None:
            return self.save_file_as()
        
        try:
            if self.table.model.df is not None:
                self.table.model.df.to_csv(self.file_path, index=False)
                self.is_modified = False
                self.update_title()
                self.update_status(f"Saved to {self.file_path}")
                return True
        except Exception as e:
            messagebox.showerror("Save Error", f"An error occurred while saving: {str(e)}")
            return False
        return False

    def save_file_as(self, event=None):
        if self.table.model.df is not None:
            new_file_path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=(("CSV Files", "*.csv"),))
            if new_file_path:
                try:
                    self.table.model.df.to_csv(new_file_path, index=False)
                    self.file_path = new_file_path
                    self.is_modified = False
                    self.update_title()
                    self.update_status(f"Saved to {self.file_path}")
                    return True
                except Exception as e:
                    messagebox.showerror("Save Error", f"An error occurred while saving: {str(e)}")
                    return False
        return False

    def export_as(self, event=None):
        if self.table.model.df is None:
            return

        filetypes = [
            ("CSV Files", "*.csv"),
            ("Excel Files", "*.xlsx"),
            ("JSON Files", "*.json"),
            ("XML Files", "*.xml"),
        ]

        export_file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=filetypes,
            title="Export As"
        )
        if not export_file_path:
            return

        try:
            df = self.table.model.df
            _, ext = os.path.splitext(export_file_path)
            ext = ext.lower()

            if ext == ".xlsx":
                df.to_excel(export_file_path, index=False, engine="openpyxl")
            elif ext == ".json":
                df.to_json(export_file_path, orient="records", indent=2, force_ascii=False)
            elif ext == ".xml":
                df.to_xml(export_file_path, index=False)
            else:
                df.to_csv(export_file_path, index=False)

            self.update_status(f"Exported to {export_file_path}")
        except Exception as e:
            messagebox.showerror("Export Error", f"An error occurred while exporting: {str(e)}")

    def show_table(self):
        if self.main_frame:
            self.main_frame.destroy()
        self.main_frame = tk.Frame(self.root)
        self.main_frame.pack(fill=tk.BOTH, expand=1)

        self.table = TrackedTable(self.main_frame, dataframe=self.df, showtoolbar=True, showstatusbar=True, table_modified_callback=self.on_table_edit)
        self.table._editor = self
        self.table.show()

    def on_table_edit(self):
        self.is_modified = True
        self.update_title()

    def ask_save_changes(self):
        if self.is_modified:
            response = messagebox.askyesnocancel("Unsaved Changes", f"Do you want to save changes to {self.file_path or 'Untitled'}?")
            if response is None: # Cancel
                return False
            if response: # Yes
                return self.save_file()
            # No - continue without saving
        return True

    def on_exit(self, event=None):
        if self.ask_save_changes():
            self.root.destroy()

    def undo(self, event=None):
        if hasattr(self, 'table') and self.table._undo_manager.undo_stack:
            self.table.undo()

    def redo(self, event=None):
        if hasattr(self, 'table') and self.table._undo_manager.redo_stack:
            self.table.redo()

    def open_search_replace(self):
        if hasattr(self, 'table'):
            SearchReplaceDialog(self.root, self.table)

if __name__ == "__main__":
    root = tk.Tk()
    if getattr(sys, "frozen", False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    icon_path = os.path.join(base_path, "csv-editor.ico")
    if os.path.exists(icon_path):
        try:
            root.iconbitmap(default=icon_path)
        except Exception:
            pass
    app = CsvEditor(root)
    root.mainloop()
