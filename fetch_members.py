import argparse
import csv
import json
import os
import re
import time
from typing import List, Optional

import requests


DEFAULT_HEADERS = {
    "User-Agent": "gyosei-scraper/1.0 (+https://example.local)",
    "Accept": "application/json",
    "Accept-Language": "ja-JP,ja;q=0.9",
}

BROWSER_HEADERS = {
    # ブラウザ相当のヘッダー群（ユーザー指定の値）
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "Accept-Language": "ja,en-US;q=0.7,en;q=0.3",
    "Connection": "keep-alive",
    "Host": "www.gyosei.or.jp",
    "Priority": "u=0, i",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "cross-site",
    "TE": "trailers",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:143.0) Gecko/20100101 Firefox/143.0",
}


def fetch_member(
    member_id: int,
    headers: Optional[dict] = None,
    max_retries: int = 0,
    retry_backoff: float = 0.5,
    retry_jitter: float = 0.25,
    verbose: bool = False,
) -> dict:
    """
    行政書士会の会員APIから単一IDのデータを取得して辞書で返す。
    エラー時は例外を送出する。
    """
    url = f"https://www.gyosei.or.jp/api/v1/members/{member_id}"
    effective_headers = {**DEFAULT_HEADERS, **(headers or {})}
    attempt = 0
    while True:
        try:
            if verbose:
                print(f"🔍 GET {url}")
            response = requests.get(url, headers=effective_headers, timeout=10)
            response.raise_for_status()
            data = response.json()
            if verbose:
                status = "✅ OK" if (isinstance(data, list) and data and "name" in data[0]) else "⚠️  No data"
                print(f"   {status} (HTTP {response.status_code})")
            if isinstance(data, list) and data:
                return data[0]
            return {"raw": data}
        except Exception as exc:
            if verbose:
                print(f"   ❌ Error: {str(exc)}")
            if attempt >= max_retries:
                raise
            # 指数バックオフ + ジッター
            sleep_s = (retry_backoff * (2 ** attempt)) + (retry_jitter * 0.5)
            if verbose:
                print(f"   🔄 Retry {attempt + 1}/{max_retries} in {sleep_s:.1f}s")
            time.sleep(sleep_s)
            attempt += 1


def fetch_members_range(
    start_id: int,
    end_id: int,
    headers: Optional[dict] = None,
    max_retries: int = 0,
    retry_backoff: float = 0.5,
    retry_jitter: float = 0.25,
) -> List[dict]:
    """
    start_idからend_idまで（両端含む）をfor文で順番に叩き、結果の配列を返す。
    途中でエラーが起きても処理は継続し、失敗要素はエラー情報付きで格納する。
    """
    results: List[dict] = []
    for member_id in range(start_id, end_id + 1):
        try:
            member = fetch_member(
                member_id,
                headers=headers,
                max_retries=max_retries,
                retry_backoff=retry_backoff,
                retry_jitter=retry_jitter,
            )
            results.append({"id": member_id, "ok": True, "data": member})
        except Exception as exc:  # requests.RequestException含む
            results.append({
                "id": member_id,
                "ok": False,
                "error": str(exc),
            })
    return results


def convert_wareki_to_gregorian(date_text: str) -> Optional[str]:
    """
    和暦（例: "昭和29年12月21日"）を西暦 YYYY-MM-DD に変換して返す。
    対応: 昭和/平成/令和/大正。パース不能なら None。
    """
    if not date_text:
        return None
    pattern = r"^(明治|大正|昭和|平成|令和)(\d+)年(\d{1,2})月(\d{1,2})日$"
    match = re.match(pattern, date_text)
    if not match:
        return None
    era, year_str, month_str, day_str = match.groups()
    year = int(year_str)
    month = int(month_str)
    day = int(day_str)

    base_year_map = {
        "明治": 1867,  # 明治1年 = 1868年 → base + year
        "大正": 1911,  # 大正1年 = 1912年
        "昭和": 1925,  # 昭和1年 = 1926年
        "平成": 1988,  # 平成1年 = 1989年
        "令和": 2018,  # 令和1年 = 2019年
    }
    gregorian_year = base_year_map.get(era)
    if gregorian_year is None:
        return None
    gregorian_year += year
    return f"{gregorian_year:04d}-{month:02d}-{day:02d}"


def normalize_whitespace(text: str) -> str:
    if text is None:
        return ""
    # 改行・タブをスペースに、連続空白を1つへ
    collapsed = re.sub(r"\s+", " ", str(text).replace("\u3000", " ")).strip()
    return collapsed


def clean_address(address: str) -> str:
    if not address:
        return ""
    # <br> をスペースに、改行削除
    no_br = re.sub(r"<\s*br\s*/?>", " ", address, flags=re.IGNORECASE)
    no_newlines = no_br.replace("\n", " ")
    return normalize_whitespace(no_newlines)


def shape_member_record(member_id: int, raw: dict) -> dict:
    """
    APIの生データからCSV用の見やすい形へ整形。
    """
    name = normalize_whitespace(raw.get("name", ""))
    registration_id = normalize_whitespace(raw.get("id_registration", ""))
    prefectural_unit = normalize_whitespace(raw.get("list_prefectural_unit", ""))
    attribute = normalize_whitespace(raw.get("list_attribute", ""))
    date_registered_raw = normalize_whitespace(raw.get("date_registered", ""))
    date_registered = convert_wareki_to_gregorian(date_registered_raw) or date_registered_raw
    office = normalize_whitespace(raw.get("office", ""))
    address_plain = clean_address(raw.get("address", ""))
    tel = normalize_whitespace(raw.get("tel", ""))
    email = normalize_whitespace(raw.get("email", ""))
    url = normalize_whitespace(raw.get("url", ""))

    return {
        "id": member_id,
        "name": name,
        "registration_id": registration_id,
        "prefectural_unit": prefectural_unit,
        "attribute": attribute,
        "date_registered": date_registered,
        "date_registered_original": date_registered_raw,
        "office": office,
        "address": address_plain,
        "tel": tel,
        "email": email,
        "url": url,
    }


FIELDNAMES = [
    "id",
    "name",
    "registration_id",
    "prefectural_unit",
    "attribute",
    "date_registered",
    "date_registered_original",
    "office",
    "address",
    "tel",
    "email",
    "url",
]


def write_members_csv(records: List[dict], output_path: str) -> None:
    fieldnames = FIELDNAMES
    with open(output_path, "w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            writer.writerow(record)


def append_member_csv(record: dict, output_path: str) -> None:
    is_new_file = not os.path.exists(output_path) or os.path.getsize(output_path) == 0
    with open(output_path, "a", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=FIELDNAMES)
        if is_new_file:
            writer.writeheader()
        writer.writerow(record)


def _parse_header_kv(header_str: str) -> Optional[tuple]:
    # 形式: "Key: Value"
    if ":" not in header_str:
        return None
    key, value = header_str.split(":", 1)
    key = key.strip()
    value = value.strip()
    if not key:
        return None
    return key, value


def _make_rate_waiter(rps: Optional[float]):
    if rps is None or rps <= 0:
        return lambda: None
    interval = 1.0 / float(rps)
    next_time = [time.monotonic()]

    def _wait():
        now = time.monotonic()
        sleep_for = next_time[0] - now
        if sleep_for > 0:
            time.sleep(sleep_for)
        # 次回許可時刻を更新（ドリフトしないようmaxで補正）
        now2 = time.monotonic()
        next_time[0] = max(next_time[0] + interval, now2 + interval)

    return _wait


def _confirm_if_needed(total_requests: int, confirm_every: int, enabled: bool, auto_yes: bool) -> bool:
    if not enabled:
        return True
    if confirm_every is None or confirm_every <= 0:
        return True
    if total_requests % confirm_every != 0:
        return True
    if auto_yes:
        return True
    try:
        ans = input("次のバッチへ進みますか？ [y/N]: ").strip().lower()
        return ans in ("y", "yes")
    except EOFError:
        # 非対話環境では自動で中断しないよう継続
        return True


def run_show_mode(start_id: int, show_count: int, sleep_sec: float, headers: Optional[dict]) -> None:
    """
    1回あたり sleep_sec 秒の間隔で順次IDを叩き、有効データを show_count 件表示して停止する。
    有効データの定義: レスポンス配列の先頭要素が辞書で、かつ "name" キーを持つ。
    表示内容: id, name, registration_id, tel, address（整形済み）
    """
    shown = 0
    current_id = start_id
    while shown < show_count:
        try:
            member = fetch_member(current_id, headers=headers)
            if isinstance(member, dict) and "name" in member:
                shaped = shape_member_record(current_id, member)
                line = (
                    f"{shown + 1:03d}: id={shaped['id']} "
                    f"name={shaped['name']} "
                    f"reg={shaped['registration_id']} "
                    f"tel={shaped['tel']} "
                    f"addr={shaped['address']}"
                )
                print(line)
                shown += 1
        except Exception:
            # 失敗は無視して次のIDへ
            pass
        finally:
            current_id += 1
            time.sleep(max(0.0, float(sleep_sec)))


if __name__ == "__main__":
    # CLI引数: 2モード
    # 1) ID範囲モード: --start と (--end | --count[=ID数])
    # 2) 件数収集モード: --start と --collect-count(=有効レコード数)
    parser = argparse.ArgumentParser(description="Fetch gyosei members and export CSV/Show")
    parser.add_argument("--start", type=int, default=188676, help="開始ID")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--end", type=int, help="終了ID（両端含む）")
    group.add_argument("--count", type=int, help="ID数（startからの件数）")
    # 件数収集モード（欠番を飛ばしつつ有効レコード数で収集）
    parser.add_argument("--collect-count", type=int, help="有効レコードをこの件数だけ収集して出力")
    # 表示モード（有効データをN件表示して停止）
    parser.add_argument("--show-count", type=int, help="有効データをこの件数だけ表示して停止（CSVは書かない）", default=None)
    parser.add_argument("--sleep-sec", type=float, help="表示モード: 1リクエストごとのインターバル秒（デフォルト1.0）", default=1.0)
    # ドライラン
    parser.add_argument("--dry-run", action="store_true", help="HTTP/CSV書き込みを行わず動作のみシミュレーション")
    # 出力/レジューム
    parser.add_argument("--output", type=str, help="単一CSVの出力パス（指定時は追記モード）")
    parser.add_argument("--state-path", type=str, help="状態ファイル(JSON)の保存/読込パス")
    parser.add_argument("--resume", action="store_true", help="状態ファイルから再開する")
    # 単一CSV出力はデフォルト（--output が必須）
    # ヘッダー関連
    parser.add_argument("--browser-headers", action="store_true", help="ブラウザ相当のヘッダーで送信する")
    # ヘッダー上書き: 複数指定可
    parser.add_argument("--header", action="append", help="追加ヘッダー 'Key: Value'。複数指定可")
    # レート制限と確認
    parser.add_argument("--rps", type=float, default=10.0, help="1秒あたりの最大リクエスト数（デフォルト10）")
    parser.add_argument("--confirm", action="store_true", help="10件ごとなどの確認プロンプトを有効化")
    parser.add_argument("--confirm-every", type=int, default=10, help="何件ごとに確認するか（デフォルト10）")
    parser.add_argument("--yes", action="store_true", help='確認を自動で"Yes"として続行')
    # リトライ
    parser.add_argument("--max-retries", type=int, default=3, help="失敗時の最大リトライ回数（デフォルト3）")
    parser.add_argument("--retry-backoff", type=float, default=0.5, help="バックオフ初期秒（デフォルト0.5）")
    parser.add_argument("--retry-jitter", type=float, default=0.25, help="バックオフのジッター（デフォルト0.25）")
    # デバッグ
    parser.add_argument("--verbose", action="store_true", help="API呼び出しの詳細を表示")
    args = parser.parse_args()

    # ベースヘッダー
    base_headers = BROWSER_HEADERS if args.browser_headers else DEFAULT_HEADERS

    extra_headers = {}
    if args.header:
        for h in args.header:
            kv = _parse_header_kv(h)
            if kv:
                k, v = kv
                extra_headers[k] = v
    final_headers = {**base_headers, **extra_headers}

    # 表示モードが指定されていれば最優先
    if args.show_count is not None and args.show_count > 0:
        run_show_mode(
            start_id=int(args.start),
            show_count=int(args.show_count),
            sleep_sec=float(args.sleep_sec),
            headers=final_headers,
        )
    # 件数収集モードが指定されていれば優先
    if args.collect_count is not None and args.collect_count > 0:
        # レジューム
        if args.resume and args.state_path and os.path.exists(args.state_path):
            try:
                with open(args.state_path, "r", encoding="utf-8") as sf:
                    st = json.load(sf)
                start_id = int(st.get("next_id", args.start))
                collected_so_far = int(st.get("collected_total", 0))
            except Exception:
                start_id = int(args.start)
                collected_so_far = 0
        else:
            start_id = int(args.start)
            collected_so_far = 0
        target_total = int(args.collect_count)
        per_csv = max(1, int(args.chunk_size_records))

        outputs = []
        batch: List[dict] = []
        collected_total = collected_so_far
        current_id = start_id
        batch_min_id: Optional[int] = None
        batch_max_id: Optional[int] = None
        rate_wait = _make_rate_waiter(args.rps)
        total_requests = 0

        while collected_total < target_total:
            try:
                rate_wait()
                if args.dry_run:
                    # すべて有効データとしてシミュレーション
                    shaped = {
                        "id": current_id,
                        "name": f"DRYRUN-{current_id}",
                        "registration_id": "",
                        "prefectural_unit": "",
                        "attribute": "",
                        "date_registered": "",
                        "date_registered_original": "",
                        "office": "",
                        "address": "",
                        "tel": "",
                        "email": "",
                        "url": "",
                    }
                else:
                    member = fetch_member(
                        current_id,
                        headers=final_headers,
                        max_retries=int(args.max_retries),
                        retry_backoff=float(args.retry_backoff),
                        retry_jitter=float(args.retry_jitter),
                        verbose=bool(args.verbose),
                    )
                    if not (isinstance(member, dict) and "name" in member):
                        # 無効レコードはスキップ
                        continue
                    shaped = shape_member_record(current_id, member)

                # 収集処理（出力 or バッファ）
                if args.output and not args.dry_run:
                    append_member_csv(shaped, args.output)
                else:
                    # ドライラン時はファイルに書かず、バッファのみ
                    batch.append(shaped)
                    batch_min_id = current_id if batch_min_id is None else min(batch_min_id, current_id)
                    batch_max_id = current_id if batch_max_id is None else max(batch_max_id, current_id)
                    if not args.dry_run and len(batch) >= per_csv:
                        filename = f"members_{batch_min_id}_{batch_max_id}.csv"
                        write_members_csv(batch, filename)
                        outputs.append({
                            "written": filename,
                            "range": [batch_min_id, batch_max_id],
                            "count": len(batch),
                        })
                        batch = []
                        batch_min_id = None
                        batch_max_id = None

                collected_total += 1
                # 状態保存（常に保存してレジュームを担保）
                if args.state_path:
                    try:
                        with open(args.state_path, "w", encoding="utf-8") as sf:
                            json.dump({
                                "next_id": current_id + 1,
                                "collected_total": collected_total,
                                "output": args.output if args.output else None,
                                "dry_run": bool(args.dry_run),
                            }, sf, ensure_ascii=False)
                    except Exception:
                        pass
            except Exception:
                # 通信エラー等はスキップして前進
                pass
            finally:
                total_requests += 1
                if not _confirm_if_needed(total_requests, int(args.confirm_every), bool(args.confirm), bool(args.yes)):
                    break
                current_id += 1

        # 端数の書き出し（バッチ出力時のみ; ドライランでは書かない）
        if batch and not args.output and not args.dry_run:
            if batch_min_id is None or batch_max_id is None:
                filename = f"members_batch_{len(outputs)+1}.csv"
            else:
                filename = f"members_{batch_min_id}_{batch_max_id}.csv"
            write_members_csv(batch, filename)
            outputs.append({
                "written": filename,
                "range": [batch_min_id, batch_max_id],
                "count": len(batch),
            })

        print(json.dumps({
            "mode": "collect",
            "outputs": outputs if not args.output else [{"written": args.output, "append": True}],
            "total_collected": collected_total,
            "state_path": args.state_path or None,
        }, ensure_ascii=False))
    else:
        # ID範囲モード（従来）
        start_id = int(args.start)
        # レジューム対応（状態ファイルがあれば next_id から再開）
        if args.resume and args.state_path and os.path.exists(args.state_path):
            try:
                with open(args.state_path, "r", encoding="utf-8") as sf:
                    st = json.load(sf)
                saved_next_id = int(st.get("next_id", start_id))
                # ユーザー指定の --start を下回らないように調整
                start_id = max(saved_next_id, start_id)
            except Exception:
                pass
        if args.end is not None:
            end_id = args.end
        elif args.count is not None and args.count > 0:
            end_id = start_id + args.count - 1
        else:
            # デフォルトは4件（従来例と同じ範囲指定の代替）
            end_id = start_id + 3

        outputs = []
        rate_wait = _make_rate_waiter(args.rps)
        collected_total = 0
        if not args.output:
            raise SystemExit("--output is required for single CSV output")
        for member_id in range(start_id, end_id + 1):
            rate_wait()
            try:
                member = fetch_member(
                    member_id,
                    headers=final_headers,
                    max_retries=int(args.max_retries),
                    retry_backoff=float(args.retry_backoff),
                    retry_jitter=float(args.retry_jitter),
                    verbose=bool(args.verbose),
                )
                if isinstance(member, dict) and "name" in member:
                    shaped = shape_member_record(member_id, member)
                    if not args.dry_run:
                        append_member_csv(shaped, args.output)
                        collected_total += 1
            except Exception:
                pass
            finally:
                if args.state_path:
                    try:
                        with open(args.state_path, "w", encoding="utf-8") as sf:
                            json.dump({
                                "mode": "range",
                                "next_id": member_id + 1,
                                "collected_total": collected_total,
                                "output": args.output,
                                "dry_run": bool(args.dry_run),
                            }, sf, ensure_ascii=False)
                    except Exception:
                        pass
        print(json.dumps({
            "mode": "range",
            "output": args.output,
            "total_written": collected_total,
            "state_path": args.state_path or None,
            "start": start_id,
            "end": end_id,
        }, ensure_ascii=False))


