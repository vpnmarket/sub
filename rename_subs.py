#!/usr/bin/env python3
"""Fetch the Mahsa subscription lists, rename every server to a fixed name,
and write the result to text files.

Usage:   python3 rename_subs.py
Output:  configs_renamed.txt   (one config per line)
         sub_base64.txt        (same list, base64 - usable as a subscription body)
Optional: python3 rename_subs.py --name "Telegram: @vpnbaz" --local DIR
          (--local reads sub files from DIR instead of downloading them)
"""
import argparse, base64, os, re, sys, urllib.parse, urllib.request

BASE = "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/refs/heads/main/"
FILES = [f"{op}/sub_{i}.txt" for op in ("mci", "mtn") for i in range(1, 5)]
SCHEMES = ("vmess://", "vless://", "trojan://", "ss://", "hysteria2://", "hy2://", "tuic://", "hysteria://")


def b64d(s):
    s = s.strip().replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))


def rename(line, name):
    line = line.strip()
    if line.startswith("vmess://"):
        txt = b64d(line[8:]).decode("utf-8")
        new = re.sub(r'"ps"\s*:\s*"(?:\\.|[^"\\])*"', '"ps": "%s"' % name, txt, count=1)
        return "vmess://" + base64.b64encode(new.encode("utf-8")).decode()
    base = line.split("#", 1)[0]
    return base + "#" + urllib.parse.quote(name, safe="")


def load(path, local):
    if local:
        raw = open(os.path.join(local, path.replace("/", "_")), "rb").read()
    else:
        raw = urllib.request.urlopen(BASE + path, timeout=60).read()
    raw = raw.strip()
    try:
        text = b64d(raw.decode()).decode("utf-8")
    except Exception:
        text = raw.decode("utf-8")
    return [l for l in text.splitlines() if l.strip().startswith(SCHEMES)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="Telegram: @vpnbaz")
    ap.add_argument("--local")
    ap.add_argument("--files", nargs="*", default=FILES)
    a = ap.parse_args()
    out = []
    for f in a.files:
        try:
            lines = load(f, a.local)
        except Exception as e:
            print("skip", f, e, file=sys.stderr)
            continue
        print(f, len(lines), "configs")
        for l in lines:
            try:
                out.append(rename(l, a.name))
            except Exception as e:
                print("  bad line skipped:", e, file=sys.stderr)
    open("configs_renamed.txt", "w", encoding="utf-8").write("\n".join(out) + "\n")
    open("sub_base64.txt", "w").write(base64.b64encode("\n".join(out).encode()).decode())
    print("total", len(out), "-> configs_renamed.txt, sub_base64.txt")


if __name__ == "__main__":
    main()
