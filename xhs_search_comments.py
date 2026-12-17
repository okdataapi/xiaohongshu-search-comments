#!/usr/bin/env python3
"""小红书评论采集：按关键词搜笔记，挑评论最多的几篇导出评论；或者直接给笔记链接。存成 CSV / Excel。

Xiaohongshu (RedNote) keyword search and note comments to CSV or Excel: search notes for a keyword, take the
most-commented ones (or the ones you pick) and export their comments; or start from note links. No login, no
cookies, no browser. Data comes from the okdata API (https://okdata.online/?src=gh-xiaohongshu-search-comments); the key goes in OKDATA_API_KEY or a
.env file. Python 3.9+, standard library only (Excel output needs `pip install openpyxl`).

    python3 xhs_search_comments.py "护手霜推荐"
    python3 xhs_search_comments.py "护手霜推荐" --notes 3 --comment-pages 2 --xlsx
    python3 xhs_search_comments.py --url "https://www.xiaohongshu.com/explore/<笔记ID>"
"""
from __future__ import annotations

import argparse
import csv
import http.client
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

VERSION = "0.1.0"
SOURCE = "gh-xiaohongshu-search-comments"
SIGN_UP = f"https://okdata.online/zh/signup/?src={SOURCE}"
API = os.environ.get("OKDATA_BASE_URL", "https://api.okdata.online").rstrip("/")
SEARCH, NOTE, COMMENTS = "xiaohongshu.search.notes", "xiaohongshu.get.note", "xiaohongshu.list.note_comments"
# Built-in prices (USD per call) for when the free catalog cannot be read; the live catalog wins.
PRICES = {SEARCH: Decimal("0.045"), NOTE: Decimal("0.045"), COMMENTS: Decimal("0.045")}
NOTE_FIELDS = ["rank", "note_id", "title", "text", "type", "published_at_beijing", "likes", "comments", "favorites",
               "shares", "author_name", "author_id", "url"]
COMMENT_FIELDS = ["note_id", "note_title", "comment_id", "reply_to", "published_at_beijing", "published_at_utc", "text",
                  "likes", "replies", "ip_location", "author_name", "author_id"]
NOTE_ID = re.compile(r"(?<![0-9a-f])([0-9a-f]{24})(?![0-9a-f])")
NOTE_IN_URL = re.compile(r"xiaohongshu\.com/(?:explore|discovery/item|notes?)/([0-9a-f]{24})")
ANY_LINK = re.compile(r"https?://[^\s，。]+")
STOP_RUN = {"unauthorized", "insufficient_balance", "key_budget_exceeded", "budget_reached"}
RETRY_STATUSES = {429, 500, 502, 503, 504}
BEIJING = timezone(timedelta(hours=8))


class ApiError(Exception):
    def __init__(self, code: str, message: str, *, charged: Optional[bool] = False, retry: str = "no",
                 retry_after: Optional[float] = None, amount: str = "0") -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.charged, self.retry, self.retry_after = code, charged, retry, retry_after
        self.amount = Decimal(str(amount or "0"))


class Okdata:
    """The okdata calls this script makes: one fresh Idempotency-Key per call, safe retries, a spending cap."""

    def __init__(self, key: str, budget: Optional[Decimal] = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.key, self.budget, self.sleep = key, budget, sleep
        self.spent, self.calls, self.balance = Decimal("0"), 0, None
        self.caps = dict(PRICES)

    def headers(self, idempotency_key: Optional[str]) -> Dict[str, str]:
        h = {"Accept": "application/json", "User-Agent": f"{SOURCE}/{VERSION}"}
        if self.key:
            h["Authorization"] = f"Bearer {self.key}"
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    def prices(self) -> Dict[str, Decimal]:
        """Current prices from the free catalog (no key, no charge); the built-in table if it cannot be read."""
        try:
            live: Dict[str, Decimal] = {}
            for e in request_json(f"{API}/v1/catalog", self.headers(None), self.sleep)["data"]["endpoints"]:
                for name in [e["id"], *(e.get("previousIds") or [])]:
                    live[name] = Decimal(str(e["maxCharge"]))
            self.caps = {k: live.get(k, v) for k, v in PRICES.items()}
        except (ApiError, KeyError, TypeError, ValueError, ArithmeticError):
            self.caps = dict(PRICES)
        return self.caps

    def call(self, endpoint: str, **params: Any) -> Dict[str, Any]:
        cap = self.caps.get(endpoint, Decimal("0"))
        if self.budget is not None and self.spent + cap > self.budget:
            raise ApiError("budget_reached", f"再调一次最多 ${cap}，会超过 --budget ${self.budget}")
        query = urlencode({k: v for k, v in params.items() if v is not None})
        self.calls += 1
        try:
            body = request_json(f"{API}/v1/{endpoint.replace('.', '/')}?{query}", self.headers(str(uuid.uuid4())), self.sleep)
        except ApiError as err:
            if err.charged:
                self.spent += err.amount
            raise
        billing = (body.get("meta") or {}).get("billing") or {}
        self.spent += Decimal(str(billing.get("amount") or "0"))
        self.balance = billing.get("balance_after", self.balance)
        return body


def _http_error(exc: HTTPError) -> ApiError:
    try:
        body = json.loads(exc.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        body = None
    if isinstance(body, dict) and "code" in body:
        return ApiError(str(body["code"]), str(body.get("message")), charged=body.get("charged", False),
                        retry=str(body.get("retry", "no")), retry_after=body.get("retry_after_seconds"),
                        amount=body.get("amount") or "0")
    return ApiError(f"http_{exc.code}", str(exc.reason), charged=None, retry="yes" if exc.code in RETRY_STATUSES else "no")


def request_json(url: str, headers: Dict[str, str], sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """GET with up to 2 retries on the same Idempotency-Key, so a lost answer is replayed rather than run twice."""
    retries, waits, ambiguous = 0, 0, False
    while True:
        try:
            with urlopen(Request(url, headers=headers), timeout=90) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            if isinstance(body, dict) and body.get("code") == "ok":
                return body
            err = (ApiError(str(body.get("code")), str(body.get("message"))) if isinstance(body, dict)
                   else ApiError("bad_response", "unexpected answer", charged=None, retry="same_key"))
        except HTTPError as exc:
            err = _http_error(exc)
        except (OSError, ValueError, http.client.HTTPException) as exc:  # network, timeout, cut-off or non-JSON body
            err = ApiError("connection_error", str(exc), charged=None, retry="same_key")
        ambiguous = ambiguous or err.charged is None
        if err.code == "rate_limited" and waits < 5:
            waits += 1
            sleep(_wait(err.retry_after, 1.0))
            continue
        if err.retry not in ("yes", "same_key") or retries == 2:
            if ambiguous and err.charged is False:
                err.charged = None  # an earlier attempt may still finish on the server
            raise err
        sleep(_wait(err.retry_after, 2.0 ** retries))
        retries += 1


def _wait(value: Any, default: float) -> float:
    try:
        return min(max(float(value), 0.0), 30.0)
    except (TypeError, ValueError):
        return default


def load_key() -> str:
    """OKDATA_API_KEY from the environment, else from a .env file in this folder or the current one."""
    key = os.environ.get("OKDATA_API_KEY", "").strip()
    for env in (Path.cwd() / ".env", Path(__file__).resolve().parent / ".env"):
        if key or not env.is_file():
            continue
        for line in env.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "OKDATA_API_KEY":
                key = value.strip().strip("'\"")
    return key


def use_utf8() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace" if stream is sys.stderr else "strict")


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def usd(amount: Any) -> str:
    return f"${Decimal(str(amount or '0')).normalize():f}"


def beijing(iso: Optional[str]) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return iso


def cell(value: Any) -> Any:
    """Text that starts like a spreadsheet formula gets a leading ' so Excel shows it instead of running it."""
    return "'" + value if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def next_cursor(body: Dict[str, Any]) -> Optional[str]:
    return (body.get("page") or {}).get("next_cursor") or None


def amount_of(body: Dict[str, Any]) -> str:
    return usd((body.get("meta") or {}).get("billing", {}).get("amount"))


def needs_lookup(target: str) -> bool:
    t = target.strip()
    return not (NOTE_IN_URL.search(t) or re.fullmatch(r"[0-9a-f]{24}", t))


def note_row(rank: int, n: Dict[str, Any]) -> Dict[str, Any]:
    author, m = n.get("author") or {}, n.get("metrics") or {}
    return {"rank": rank, "note_id": n.get("id"), "title": n.get("title"), "text": n.get("text"), "type": n.get("type"),
            "published_at_beijing": beijing(n.get("published_at")), "likes": m.get("likes"), "comments": m.get("comments"),
            "favorites": m.get("favorites"), "shares": m.get("shares"), "author_name": author.get("name"),
            "author_id": author.get("id"), "url": n.get("url")}


def search(ok: Okdata, args: argparse.Namespace) -> List[Dict[str, Any]]:
    body = ok.call(SEARCH, query=args.keyword, sort=args.sort, type=args.type, time=args.time)
    notes = [note_row(i, n) for i, n in enumerate(body["data"]["items"], 1)]
    log(f"搜索“{args.keyword}”：{len(notes)} 篇笔记，扣费 {amount_of(body)}")
    return notes


def choose(notes: List[Dict[str, Any]], args: argparse.Namespace) -> List[Dict[str, Any]]:
    """--pick positions, else the --notes notes with the most comments."""
    if args.pick:
        return [notes[i - 1] for i in args.pick if 0 < i <= len(notes)]
    commented = [n for n in notes if (n.get("comments") or 0) > 0]
    return sorted(commented, key=lambda n: -(n.get("comments") or 0))[:args.notes]


def note_from_link(ok: Okdata, target: str) -> Dict[str, Any]:
    """A note from a note ID or xiaohongshu.com link (no call), or a share text / xhslink.com short link (one call)."""
    t = target.strip()
    found = NOTE_IN_URL.search(t) or (re.fullmatch(r"[0-9a-f]{24}", t) and NOTE_ID.search(t))
    if found:
        return {"rank": "", "note_id": found.group(1), "title": ""}
    link = ANY_LINK.search(t)
    if not link:
        raise ApiError("invalid_params", f"认不出小红书笔记链接或笔记 ID：{t[:60]!r}")
    body = ok.call(NOTE, url=link.group(0))
    note = note_row(0, body["data"]["item"])
    log(f"  解析链接：{(note['title'] or note['text'] or '')[:30]}，扣费 {amount_of(body)}")
    return note


def comment_rows(ok: Okdata, note: Dict[str, Any], args: argparse.Namespace) -> Iterator[Dict[str, Any]]:
    """One note's comments page by page, each once; a page with nothing new ends the paging."""
    cursor, seen, title = None, set(), (note.get("title") or note.get("text") or "")[:60]
    for page in range(1, args.comment_pages + 1):
        body = ok.call(COMMENTS, id=note["note_id"], sort=args.comment_sort, cursor=cursor)
        items = body["data"]["items"]
        fresh = [c for c in items if str(c.get("id")) not in seen]
        seen.update(str(c.get("id")) for c in fresh)
        repeated = f"（{len(items) - len(fresh)} 条和前面重复，已去掉）" if len(fresh) < len(items) else ""
        log(f"  评论第 {page} 页：{len(items)} 条{repeated}，扣费 {amount_of(body)}")
        for c in fresh:
            author = c.get("author") or {}
            yield {"note_id": note["note_id"], "note_title": title, "comment_id": c.get("id"), "reply_to": c.get("parent_id"),
                   "published_at_beijing": beijing(c.get("published_at")), "published_at_utc": c.get("published_at"),
                   "text": c.get("text"), "likes": c.get("likes"), "replies": c.get("replies"),
                   "ip_location": c.get("ip_location"), "author_name": author.get("name"), "author_id": author.get("id")}
        cursor = next_cursor(body)
        if not cursor or (items and not fresh):
            return


class Masker:
    """--hide-names: commenters become 用户1, 用户2… and @mentions in the text become @某用户."""

    def __init__(self) -> None:
        self.names: Dict[str, str] = {}

    def __call__(self, r: Dict[str, Any]) -> Dict[str, Any]:
        label = self.names.setdefault(str(r.get("author_id") or r.get("author_name")), f"用户{len(self.names) + 1}")
        text = re.sub(r"@[^\s@:：,，]+", "@某用户", r.get("text") or "")
        return {**r, "author_name": label, "author_id": "", "text": text}


def save(rows: List[Dict[str, Any]], base: Path, fields: List[str], xlsx: bool, as_json: bool) -> List[str]:
    base.parent.mkdir(parents=True, exist_ok=True)
    files = [str(base.with_suffix(".csv"))]
    with open(files[0], "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel opens the Chinese text correctly
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: cell(v) for k, v in r.items()} for r in rows)
    if as_json:
        files.append(str(base.with_suffix(".jsonl")))
        with open(files[-1], "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    if xlsx:
        try:
            from openpyxl import Workbook  # optional dependency
        except ImportError:
            log("  没装 openpyxl，跳过 Excel（pip install openpyxl）；CSV 用 Excel 也能直接打开")
            return files
        wb = Workbook()
        ws = wb.active
        ws.append(fields)
        for r in rows:
            ws.append([r.get(k) for k in fields])
            for c in ws[ws.max_row]:
                if isinstance(c.value, str):
                    c.data_type = "s"  # stored as text: a comment starting with = stays a comment
        files.append(str(base.with_suffix(".xlsx")))
        wb.save(files[-1])
    return files


def parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="小红书按关键词搜笔记、导出评论成 CSV / Excel（okdata API，不用登录小红书）。Xiaohongshu (RedNote) search and comments to CSV or Excel.")
    p.add_argument("keyword", nargs="?", help="搜索关键词，如 护手霜推荐 / the search keyword")
    p.add_argument("--url", action="append", default=[], help="笔记链接、分享文字或笔记 ID，可以给多次；给了就不搜索")
    p.add_argument("--sort", choices=["general", "latest", "popular"], default="general", help="搜索排序：general 综合（默认）、latest 最新、popular 最热")
    p.add_argument("--type", choices=["all", "video", "image"], default="all", help="笔记类型：all（默认）、video 视频、image 图文")
    p.add_argument("--time", choices=["all", "day", "week", "half_year"], default="all", help="发布时间：all（默认）、day、week、half_year")
    p.add_argument("--notes", type=int, default=1, help="导出评论最多的几篇笔记的评论（默认 1）")
    p.add_argument("--pick", help="改成按搜索结果的序号挑笔记，如 1,3,5")
    p.add_argument("--comment-pages", type=int, default=1, help="每篇读几页评论，每页约 10 条（默认 1）")
    p.add_argument("--comment-sort", choices=["latest", "most_liked"], help="评论排序：latest 最新、most_liked 点赞最多（默认按平台顺序）")
    p.add_argument("--out", default="out", help="输出目录（默认 out）")
    p.add_argument("--xlsx", action="store_true", help="另存 Excel（需要 openpyxl）")
    p.add_argument("--json", action="store_true", help="另存 JSON Lines")
    p.add_argument("--hide-names", action="store_true", help="昵称换成 用户1、用户2…（分享导出结果前用）")
    p.add_argument("--budget", type=Decimal, default=Decimal("0.5"), help="这次最多花多少美元（默认 0.5）")
    p.add_argument("--dry-run", action="store_true", help="只看计划和最多花多少，不调用收费接口")
    args = p.parse_args(argv)
    if args.notes < 1 or args.comment_pages < 1:
        p.error("--notes 和 --comment-pages 至少是 1")
    try:
        args.pick = [int(x) for x in args.pick.split(",")] if args.pick else []
    except ValueError:
        p.error("--pick 写成逗号分隔的序号，如 1,3,5")
    if not args.keyword and not args.url:
        p.error("给一个搜索关键词，或者用 --url 给笔记链接")
    return args


def plan(args: argparse.Namespace, caps: Dict[str, Decimal]) -> Decimal:
    """Print what the run will fetch and return the most it can cost."""
    notes = len(args.url) if args.url else (len(args.pick) or args.notes)
    lookups = sum(needs_lookup(u) for u in args.url)
    most = caps[NOTE] * lookups + caps[COMMENTS] * notes * args.comment_pages + (Decimal("0") if args.url else caps[SEARCH])
    steps = [] if args.url else [f"搜索 1 次 {usd(caps[SEARCH])}"]
    steps += [f"解析 {lookups} 个短链，每个 {usd(caps[NOTE])}"] if lookups else []
    steps += [f"{notes} 篇笔记 × 最多 {args.comment_pages} 页评论，每页 {usd(caps[COMMENTS])}"]
    log(f"计划：{'；'.join(steps)}；最多 {usd(most)}")
    return most


def slug(text: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", text).strip("_")[:40] or "notes"


def main(argv: Optional[List[str]] = None) -> int:
    use_utf8()
    args = parse_args(argv)
    key = load_key()
    ok = Okdata(key, budget=args.budget)
    most = plan(args, ok.prices())
    over = most > args.budget
    if over:
        log(f"最多要 {usd(most)}，超过了 --budget {usd(args.budget)}：调大 --budget 或减少 --notes / --comment-pages")
    if args.dry_run:
        return 3 if over else 0
    if not key:
        log(f"还没有 Key：到 {SIGN_UP} 注册，新 key 自带 $0.20 试用额度。")
        log("拿到后 export OKDATA_API_KEY=okd_...（或写进 .env），再跑同一条命令。")
        return 2
    if over:
        return 3
    mask = Masker() if args.hide_names else None
    base = Path(args.out) / (slug(args.keyword) if args.url == [] else "links")
    notes: List[Dict[str, Any]] = []
    comments: List[Dict[str, Any]] = []
    stopped: Optional[ApiError] = None
    files: List[str] = []
    try:
        if args.url:
            chosen = []
            for u in args.url:
                try:
                    chosen.append(note_from_link(ok, u))
                except ApiError as err:
                    if err.code in STOP_RUN:
                        raise
                    log(f"  跳过 {u[:60]}：{err}")
        else:
            notes = search(ok, args)
            chosen = choose(notes, args)
            for n in chosen:
                log(f"  选了 #{n['rank']}：{(n['title'] or n['text'] or '')[:30]}（{n['comments']} 条评论）")
        for n in chosen:
            log(f"[{n['note_id']}]")
            try:
                comments.extend(comment_rows(ok, n, args))
            except ApiError as err:
                if err.code in STOP_RUN:
                    raise
                log(f"  跳过：{err}（扣费：{'是' if err.charged else '未知' if err.charged is None else '否'}）")
    except ApiError as err:
        stopped = err
    if notes:
        files += save([mask(n) if mask else n for n in notes], base / "notes", NOTE_FIELDS, args.xlsx, args.json)
    if comments:
        files += save([mask(c) if mask else c for c in comments], base / "comments", COMMENT_FIELDS, args.xlsx, args.json)
    if files:
        log(f"笔记 {len(notes)} 篇，评论 {len(comments)} 条，存到 {', '.join(files)}")
    if stopped:
        log(f"停下了：{stopped}；已经拿到的已存好")
    balance = f"，余额 {usd(ok.balance)}" if ok.balance is not None else ""
    log(f"调用 {ok.calls} 次，共扣费 {usd(ok.spent)}{balance}。")
    return 1 if stopped and stopped.code != "budget_reached" else 0


if __name__ == "__main__":
    sys.exit(main())
