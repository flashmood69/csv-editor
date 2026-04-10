# CSV Editor

![CSV Editor](csv-editor.png)

A simple and powerful CSV editor built with Python and Tkinter. This tool allows you to easily view, edit, and manage CSV files with a user-friendly graphical interface. It also includes unique features like column translation using Google Translate, a full undo/redo system, and Search & Replace functionality.

## Features

- **File Operations**: Create new CSV files, open existing ones, save changes, and export to CSV, Excel (.xlsx), JSON, or XML formats.
- **Table Editing**: Add or delete rows and columns, and edit cell values directly in the table.
- **Column Translation**: Translate the entire contents of a column to another language using the integrated Google Translate feature. Right-click any column and select "Translate Column" to get started.
- **Search & Replace**: Find and replace text within your CSV data with support for matching the current occurrence, all matches, or navigating between matches.
- **Undo/Redo System**: A full undo/redo system with mergeable commands, allowing you to efficiently revert and reapply changes.
- **Status Bar**: Real-time feedback on the application's status and unsaved changes.
- **Keyboard Shortcuts**: Efficiently perform common tasks using standard shortcuts.

## Prerequisites

- Python 3.x
- `pandas`
- `tkinter` (usually included with Python)
- `pandastable`
- `deep-translator`

## Installation

1. Clone the repository:
   ```bash
   git clone https://github.com/flashmood69/csv-editor.git
   cd csv-editor
   ```

2. Install the required dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Usage

Run the application using Python:

```bash
python csv-editor.py
```

### Translating a Column

1. Right-click on a column header or any cell in the column you wish to translate.
2. Select **Translate Column** from the context menu.
3. Choose the source and target languages in the dialog that appears.
4. (Optional) Provide context or a separator to refine the translation.
5. Click **Translate**. A new column with the translated content will be added next to the original.

## Keyboard Shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+N` | New File |
| `Ctrl+O` | Open File |
| `Ctrl+S` | Save File |
| `Ctrl+Shift+S` | Save As |
| `Ctrl+Z` | Undo |
| `Ctrl+Y` | Redo |
| `Ctrl+F` | Search & Replace |
| `Ctrl+Q` | Exit Application |

## License

This project is open-source and available under the [Unlicense License](LICENSE).
