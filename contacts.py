# 개인 연락처의 복사 계획·검증·이름 검색을 수행하며 전화는 걸지 않는다.
import argparse
import hashlib
import json
import pathlib
import re
import unicodedata

PRIVATE = pathlib.Path.home() / ".phone-assistant/contacts.json"
PREFIX = "vnd.android.cursor.item/"
ORIGIN = PREFIX + "vnd.phoneassistant.phone.origin"


def text(value):
    return unicodedata.normalize("NFC", str(value or "")).strip()


def number(value):
    value = re.sub(r"[\s().-]", "", text(value))
    return "0" + value[3:] if value.startswith("+82") else value


def spoken_title(value):
    value = text(value).removesuffix("님").strip()
    match = re.fullmatch(r"([가-힣]{2,4}?)(?:\s*(변호사|대표|이사|실장|지점장|원장|사장|선생|선배|형))?", value)
    if not match:
        return None
    return match[1] + (" " + match[2] if match[2] else "") + "님"


def phones(contact):
    return {number(row.get("data1")) for row in contact["rows"]
            if row["mimetype"] == PREFIX + "phone_v2" and row.get("data1")}


def portable(contact):
    rows = []
    seen = set()
    for original in contact["rows"]:
        row = dict(original)
        # RCS 사용 가능 여부는 원본 폰의 통신 상태이므로 다른 폰에 복사하지 않는다.
        if row["mimetype"] in (PREFIX + "rcs_data", ORIGIN):
            continue
        if row["mimetype"] == PREFIX + "photo":
            row.pop("data14", None)  # 폰마다 다른 사진 파일 식별자
        key = row_key(row)
        if key not in seen:
            seen.add(key)
            rows.append(row)
    return rows


def row_key(original):
    row = {k: v for k, v in original.items() if k not in ("is_primary", "is_super_primary") and v not in (None, "")}
    mime = row["mimetype"]
    if mime == PREFIX + "group_membership":
        row.pop("data1", None)
    elif mime == PREFIX + "phone_v2":
        row["data1"] = number(row.get("data1"))
        row.pop("data4", None)
    elif mime == PREFIX + "photo":
        row.pop("data14", None)
    elif mime == PREFIX + "name":
        for i in range(10, 16):
            row.pop("data" + str(i), None)
    row = {k: text(v) if isinstance(v, (str, int, float)) else v for k, v in row.items()}
    return json.dumps(row, ensure_ascii=False, sort_keys=True)


def origin(contact):
    return "source:" + hashlib.sha256(str(contact["lookup"]).encode("utf-8")).hexdigest()


def identity(contact):
    return text(contact.get("display_name")), frozenset(phones(contact))


def plan(source, target):
    existing = {origin for c in target["contacts"] for r in c["rows"]
                if r["mimetype"] == ORIGIN for origin in [r.get("data1")]}
    by_identity = {}
    for contact in target["contacts"]:
        by_identity.setdefault(identity(contact), set()).update(map(row_key, portable(contact)))
    added, matched = [], 0
    for contact in source["contacts"]:
        rows = portable(contact)
        if origin(contact) in existing or set(map(row_key, rows)) <= by_identity.get(identity(contact), set()):
            matched += 1
            continue
        added.append({"origin": origin(contact), "starred": contact.get("starred", 0), "rows": rows})
    return {"schema": 1, "contacts": added}, matched


def verify(source, target):
    by_origin, by_identity = {}, {}
    for contact in target["contacts"]:
        by_identity.setdefault(identity(contact), []).append(contact)
        for row in contact["rows"]:
            if row["mimetype"] == ORIGIN:
                by_origin[row.get("data1")] = contact
    missing_contacts, missing_rows, missing_numbers = [], 0, 0
    for contact in source["contacts"]:
        candidates = [by_origin[origin(contact)]] if origin(contact) in by_origin else by_identity.get(identity(contact), [])
        if not candidates:
            missing_contacts.append(contact["_id"])
            missing_numbers += len(phones(contact))
            continue
        found_rows = {row_key(row) for c in candidates for row in portable(c)}
        missing_rows += len({row_key(row) for row in portable(contact)} - found_rows)
        missing_numbers += len(phones(contact) - set().union(*(phones(c) for c in candidates)))
    return {"source_contacts": len(source["contacts"]), "target_contacts": len(target["contacts"]),
            "missing_contacts": missing_contacts, "missing_numbers": missing_numbers, "missing_rows": missing_rows}


def index(source):
    result = []
    for c in source["contacts"]:
        aliases = {text(r.get("data1")) for r in c["rows"] if r["mimetype"] == PREFIX + "nickname" and r.get("data1")}
        result.append({"id": str(c["_id"]), "name": text(c.get("display_name")),
                       "aliases": sorted(aliases), "phones": sorted(phones(c))})
    return {"schema": 1, "source": "selected-phone", "contacts": result}


def find(data, query):
    query = text(query).casefold()
    if not query:
        raise ValueError("검색할 이름이 필요합니다")
    exact, partial = [], []
    for c in data["contacts"]:
        names = [text(n).casefold() for n in [c["name"], *c["aliases"]] if text(n)]
        if query in names:
            exact.append(c)
        elif any(query in n for n in names):
            partial.append(c)
    matches = exact or partial
    return {"matches": matches, "needs_clarification": len(matches) != 1 or len(matches[0]["phones"]) != 1}


def read(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data.get("schema") != 1 or not isinstance(data.get("contacts"), list):
        raise ValueError("연락처 파일 형식 오류")
    return data


def write_new(path, data):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="개인 연락처 이전·검증·이름 검색. 자동 발신 없음")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "verify"):
        command = sub.add_parser(action)
        command.add_argument("source", type=pathlib.Path)
        command.add_argument("target", type=pathlib.Path)
        if action == "plan": command.add_argument("output", type=pathlib.Path)
    command = sub.add_parser("index")
    command.add_argument("source", type=pathlib.Path)
    command.add_argument("output", type=pathlib.Path)
    command = sub.add_parser("find")
    command.add_argument("query")
    command.add_argument("--file", type=pathlib.Path, default=PRIVATE)
    args = parser.parse_args()
    if args.action == "plan":
        result, skipped = plan(read(args.source), read(args.target))
        write_new(args.output, result)
        print(json.dumps({"to_add": len(result["contacts"]), "already_present": skipped}))
    elif args.action == "verify":
        result = verify(read(args.source), read(args.target))
        print(json.dumps(result))
        raise SystemExit(int(bool(result["missing_contacts"] or result["missing_numbers"] or result["missing_rows"])))
    elif args.action == "index":
        result = index(read(args.source)); write_new(args.output, result)
        print(json.dumps({"indexed": len(result["contacts"])}))
    else:
        print(json.dumps(find(read(args.file), args.query), ensure_ascii=False))
