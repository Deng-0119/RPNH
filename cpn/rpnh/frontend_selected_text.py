"""Explicit DSH browser UTF-8 snapshots: presentation only, no paths opened."""
from __future__ import annotations
import base64,binascii
from pathlib import PurePosixPath
from .ordinary_selected_files import SELECTED_TEXT_BYTE_LIMIT,SelectedLocalTextInput

# Known non-text types are outside this explicit product capability; ordinary
# text labels otherwise use the original member validation.
_NON_TEXT=frozenset({".pdf",".zip",".gz",".tar",".rar",".7z",".png",".jpg",".jpeg",".gif",
                     ".webp",".bmp",".ico",".svg",".tif",".tiff",".doc",".docx",
                     ".xls",".xlsx",".ppt",".pptx",".mp3",".mp4",".wav",".mov",".avi"})
class SelectedTextInputError(ValueError):pass
class SelectedTextSizeError(SelectedTextInputError):pass
def decode_selected_browser_texts(records:object)->tuple[SelectedLocalTextInput,...]:
    if type(records) is not list or not records:
        raise SelectedTextInputError("Select at least one UTF-8 text file.")
    selected=[];labels=set();total=0
    encoded_limit=4*((SELECTED_TEXT_BYTE_LIMIT+2)//3)
    for row in records:
        if type(row) is not dict or set(row)!={"label","data"}:
            raise SelectedTextInputError("Invalid selected text file fields.")
        label,data=row["label"],row["data"]
        if (type(label) is not str or not label or "/" in label or "\\" in label or
                PurePosixPath(label).suffix.lower() in _NON_TEXT or type(data) is not str or label in labels):
            raise SelectedTextInputError("Select distinct plain UTF-8 text file labels only.")
        if len(data)>encoded_limit:
            raise SelectedTextSizeError("Selected text exceeds the existing input byte limit.")
        try:raw=base64.b64decode(data,validate=True)
        except (ValueError,binascii.Error):
            raise SelectedTextInputError("Invalid selected browser file bytes.") from None
        if raw.startswith((b"%PDF-",b"PK\x03\x04",b"PK\x05\x06",b"PK\x07\x08")):
            raise SelectedTextInputError("PDF and container files are not supported by this text intake.")
        total+=len(raw)
        if total>SELECTED_TEXT_BYTE_LIMIT:
            raise SelectedTextSizeError("Selected text exceeds the existing input byte limit.")
        try:item=SelectedLocalTextInput(label,raw.decode("utf-8",errors="strict"))
        except (UnicodeError,TypeError,ValueError):
            raise SelectedTextInputError("Selected files must be strict UTF-8 text and valid labels.") from None
        labels.add(label);selected.append(item)
    return tuple(selected)

