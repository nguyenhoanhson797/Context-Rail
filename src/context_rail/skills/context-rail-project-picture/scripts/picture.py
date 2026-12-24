#!/usr/bin/env python3
"""Soạn và kiểm picture schema 1 của Context Rail 5.4.0 (chỉ thư viện chuẩn).

python -I scripts/picture.py --compose input.json   # in JSON hoàn chỉnh ra stdout
python -I scripts/picture.py picture.draft.json     # kiểm và in pass

Mẫu tối thiểu dùng cho compose; chính sách charter mở rộng (gates,
decision_rights, approval, delegation, ...) được giữ nguyên nếu người soạn
đưa vào, không bị ép bỏ để qua kiểm. Mã nguồn đi kèm không thay thế Rail:
`rail init --draft-file` / `rail import` vẫn là nơi kiểm đầy đủ theo pack.
"""

import copy
import json
import re
import sys
import unicodedata

ROOT_KEYS = ("schema", "pack", "goal", "vision", "scope", "wont", "charter")
CHARTER_KEYS = (
    "schema",
    "project",
    "protected_files",
    "gates",
    "human_in_loop",
    "budgets",
    "thresholds",
    "change_rule",
    "decision_rights",
    "default_branch",
    "remote",
    "allow_push",
    "reviewer_different_model",
    "mode",
    "approval",
    "delegation",
)
CHARTER_REQUIRED = ("schema", "project", "default_branch")
CHARTER_EXTRA_KEYS = tuple(
    key for key in CHARTER_KEYS if key not in ("schema", "project", "default_branch")
)
PIECE_KEYS = ("title", "body")
SCOPE_KEYS = ("title", "body", "priority")
WONT_KEYS = ("title", "reason")
PROJECT_KEYS = ("goal", "vision", "scope", "wont")
PRIORITIES = ("must", "should", "could")
USAGE = (
    "cách dùng:\n"
    "  python -I scripts/picture.py --compose input.json\n"
    "  python -I scripts/picture.py picture.draft.json"
)


class PictureError(Exception):
    def __init__(self, path, message):
        super().__init__(message)
        self.path = path
        self.message = message


class _Pairs(list):
    """Giữ nguyên các cặp khóa của một object để phát hiện khóa trùng."""


def _key_path(path, key):
    return "%s.%s" % (path, key) if path != "$" else "$." + key


def _index_path(path, index):
    return "%s[%d]" % (path, index)


def _reject_constant(token):
    raise ValueError("giá trị JSON không hợp lệ: %s" % token)


def _to_plain(node, path="$"):
    if isinstance(node, _Pairs):
        result = {}
        for key, value in node:
            child = _key_path(path, key)
            if key in result:
                raise PictureError(child, 'khóa "%s" bị trùng' % key)
            result[key] = _to_plain(value, child)
        return result
    if isinstance(node, list):
        return [_to_plain(value, _index_path(path, i)) for i, value in enumerate(node)]
    return node


def load_json(filename):
    try:
        with open(filename, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise PictureError(None, "không đọc được tệp %r: %s" % (filename, reason))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PictureError(
            None,
            "tệp %r không phải UTF-8 (byte lỗi ở vị trí %d)" % (filename, exc.start),
        )
    try:
        parsed = json.loads(
            text, object_pairs_hook=_Pairs, parse_constant=_reject_constant
        )
    except json.JSONDecodeError as exc:
        raise PictureError(
            None,
            "lỗi cú pháp JSON tại dòng %d, cột %d: %s"
            % (exc.lineno, exc.colno, exc.msg),
        )
    except ValueError as exc:
        raise PictureError(None, "lỗi JSON: %s" % exc)
    return _to_plain(parsed)


def need_object(value, path):
    if type(value) is not dict:
        raise PictureError(path, "phải là object JSON")
    return value


def check_keys(value, path, required, allowed, compose_charter=False):
    for key in value:
        if key in allowed:
            continue
        if path == "$.charter":
            if compose_charter and key == "project":
                message = (
                    "--compose chỉ nhận mẫu tối thiểu đã bỏ hẳn charter.project; "
                    "khóa project nằm ngoài mẫu tối thiểu"
                )
            else:
                message = (
                    "khóa ngoài mẫu tối thiểu; chỉ chấp nhận %s và không tự xóa "
                    "chính sách hay quyền mở rộng của charter"
                    % ", ".join(allowed)
                )
        else:
            message = "khóa thừa ngoài mẫu tối thiểu"
        raise PictureError(_key_path(path, key), message)
    for key in required:
        if key not in value:
            raise PictureError(_key_path(path, key), "thiếu khóa bắt buộc")


def need_text(value, path):
    if type(value) is not str:
        raise PictureError(path, "phải là chuỗi")
    if not value.strip():
        raise PictureError(path, "không được rỗng hoặc chỉ có khoảng trắng")
    return value


def need_schema(value, path):
    if type(value) is bool:
        raise PictureError(path, "schema phải là số nguyên 1, không phải bool")
    if type(value) is not int or value != 1:
        raise PictureError(path, "schema phải bằng số nguyên 1")
    return value


def need_piece(value, path):
    need_object(value, path)
    check_keys(value, path, PIECE_KEYS, PIECE_KEYS)
    return {
        "title": need_text(value["title"], _key_path(path, "title")),
        "body": need_text(value["body"], _key_path(path, "body")),
    }


def need_scope(value, path):
    if type(value) is not list:
        raise PictureError(path, "phải là list")
    if not value:
        raise PictureError(path, "không được rỗng; cần ít nhất một mục priority=must")
    entries = []
    has_must = False
    for index, item in enumerate(value):
        item_path = _index_path(path, index)
        need_object(item, item_path)
        check_keys(item, item_path, SCOPE_KEYS, SCOPE_KEYS)
        title = need_text(item["title"], _key_path(item_path, "title"))
        body = need_text(item["body"], _key_path(item_path, "body"))
        priority = item["priority"]
        if type(priority) is not str:
            raise PictureError(
                _key_path(item_path, "priority"),
                "priority phải là chuỗi must, should hoặc could",
            )
        if priority not in PRIORITIES:
            raise PictureError(
                _key_path(item_path, "priority"),
                "priority sai: %r; phải là must, should hoặc could" % priority,
            )
        if priority == "must":
            has_must = True
        entries.append({"title": title, "body": body, "priority": priority})
    if not has_must:
        raise PictureError(path, "cần ít nhất một mục priority=must")
    return entries


def need_wont(value, path):
    if type(value) is not list:
        raise PictureError(path, "phải là list (có thể rỗng)")
    entries = []
    for index, item in enumerate(value):
        item_path = _index_path(path, index)
        need_object(item, item_path)
        check_keys(item, item_path, WONT_KEYS, WONT_KEYS)
        entries.append(
            {
                "title": need_text(item["title"], _key_path(item_path, "title")),
                "reason": need_text(item["reason"], _key_path(item_path, "reason")),
            }
        )
    return entries


def _slug_base(title, _path):
    """Cùng quy tắc slug của Rail 5.4.0: ascii, lowercase, '-' và tối đa 80 ký tự."""
    text = unicodedata.normalize("NFKD", title)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    text = text[:80].rstrip("-")
    return text or "untitled"


def compute_slugs(goal, vision, scope):
    bases = [
        _slug_base(goal["title"], "$.goal.title"),
        _slug_base(vision["title"], "$.vision.title"),
    ]
    for index, entry in enumerate(scope):
        bases.append(_slug_base(entry["title"], "$.scope[%d].title" % index))
    used = {"wont"}
    slugs = []
    for base in bases:
        candidate = base
        number = 1
        while candidate in used:
            number += 1
            candidate = "%s-%d" % (base, number)
        used.add(candidate)
        slugs.append(candidate)
    return {
        "goal": slugs[0],
        "vision": slugs[1],
        "scope": slugs[2:],
        "wont": "wont",
    }


def need_string(value, path, label="giá trị"):
    if type(value) is not str:
        raise PictureError(path, "%s phải là chuỗi" % label)
    if not value.strip():
        raise PictureError(path, "%s không được rỗng hoặc chỉ có khoảng trắng" % label)
    return value


def need_project(value, slugs):
    path = "$.charter.project"
    need_object(value, path)
    check_keys(value, path, PROJECT_KEYS, PROJECT_KEYS)
    goal = need_string(value["goal"], _key_path(path, "goal"), "slug goal")
    if goal != slugs["goal"]:
        raise PictureError(
            _key_path(path, "goal"),
            "slug goal không khớp goal.title: mong đợi %r, nhận được %r"
            % (slugs["goal"], goal),
        )
    vision = need_string(value["vision"], _key_path(path, "vision"), "slug vision")
    if vision != slugs["vision"]:
        raise PictureError(
            _key_path(path, "vision"),
            "slug vision không khớp vision.title: mong đợi %r, nhận được %r"
            % (slugs["vision"], vision),
        )
    scope_path = _key_path(path, "scope")
    scope = value["scope"]
    if type(scope) is not list:
        raise PictureError(scope_path, "phải là list slug theo thứ tự scope")
    for index, item in enumerate(scope):
        need_string(item, _index_path(scope_path, index), "slug scope")
    expected = slugs["scope"]
    if scope != expected:
        if len(scope) != len(expected):
            raise PictureError(
                scope_path,
                "phải giữ đúng thứ tự và đủ slug scope: mong đợi %r, nhận được %r"
                % (expected, scope),
            )
        for index, (got, want) in enumerate(zip(scope, expected)):
            if got != want:
                raise PictureError(
                    _index_path(scope_path, index),
                    "slug scope sai hoặc sai thứ tự: mong đợi %r, nhận được %r"
                    % (want, got),
                )
    wont_path = _key_path(path, "wont")
    wont = value["wont"]
    if type(wont) is not list:
        raise PictureError(wont_path, 'luôn phải là ["wont"]')
    for index, item in enumerate(wont):
        if type(item) is not str:
            raise PictureError(_index_path(wont_path, index), 'phải là chuỗi "wont"')
    if wont != ["wont"]:
        raise PictureError(wont_path, 'luôn phải là ["wont"]')
    return {
        "goal": goal,
        "vision": vision,
        "scope": list(scope),
        "wont": ["wont"],
    }


def _charter_extras(charter):
    return {
        key: copy.deepcopy(charter[key])
        for key in CHARTER_EXTRA_KEYS
        if key in charter
    }


def parse_picture(data, compose):
    need_object(data, "$")
    check_keys(data, "$", ROOT_KEYS, ROOT_KEYS)
    need_schema(data["schema"], "$.schema")
    pack = need_text(data["pack"], "$.pack")
    goal = need_piece(data["goal"], "$.goal")
    vision = need_piece(data["vision"], "$.vision")
    scope = need_scope(data["scope"], "$.scope")
    wont = need_wont(data["wont"], "$.wont")

    charter = data["charter"]
    need_object(charter, "$.charter")
    if compose:
        check_keys(
            charter,
            "$.charter",
            ("schema", "default_branch"),
            ("schema", "default_branch", *CHARTER_EXTRA_KEYS),
            compose_charter=True,
        )
    else:
        check_keys(
            charter,
            "$.charter",
            CHARTER_REQUIRED,
            CHARTER_KEYS,
        )
    need_schema(charter["schema"], "$.charter.schema")
    branch = need_text(charter["default_branch"], "$.charter.default_branch")

    slugs = compute_slugs(goal, vision, scope)
    if compose:
        project = {
            "goal": slugs["goal"],
            "vision": slugs["vision"],
            "scope": list(slugs["scope"]),
            "wont": ["wont"],
        }
    else:
        project = need_project(charter["project"], slugs)

    result_charter = {
        "schema": 1,
        "project": project,
        "default_branch": branch,
    }
    result_charter.update(_charter_extras(charter))
    return {
        "schema": 1,
        "pack": pack,
        "goal": goal,
        "vision": vision,
        "scope": scope,
        "wont": wont,
        "charter": result_charter,
    }


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    if len(argv) == 1 and argv[0] in ("-h", "--help"):
        print(USAGE)
        return 0
    if len(argv) == 2 and argv[0] == "--compose":
        compose, filename = True, argv[1]
    elif len(argv) == 1 and not argv[0].startswith("-"):
        compose, filename = False, argv[0]
    else:
        print("lỗi: tham số không hợp lệ\n" + USAGE, file=sys.stderr)
        return 2
    try:
        data = load_json(filename)
        result = parse_picture(data, compose)
    except PictureError as exc:
        prefix = "lỗi tại %s: " % exc.path if exc.path else "lỗi: "
        print(prefix + exc.message, file=sys.stderr)
        return 1
    if compose:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("pass")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
