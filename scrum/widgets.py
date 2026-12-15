import re

from django_ckeditor_5.widgets import CKEditor5Widget

_EMPTY_HTML_RE = re.compile(
    r"^(?:\s|&nbsp;|\xa0|<p>|</p>|<br\s*/?>)*$", re.IGNORECASE
)


class Base64CKEditor5Widget(CKEditor5Widget):
    class Media(CKEditor5Widget.Media):
        js = CKEditor5Widget.Media.js + ["js/ckeditor_base64_upload.js"]

    def value_from_datadict(self, data, files, name):
        value = super().value_from_datadict(data, files, name)
        if isinstance(value, str) and _EMPTY_HTML_RE.match(value):
            return ""
        return value
