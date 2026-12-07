#!/usr/bin/env python3
"""Fetch the Mahsa subscription lists, rename every server, write a base64 sub."""
import argparse, base64, re, sys, urllib.parse, urllib.request

BASE = "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/refs/heads/main/"
MASTER = "https://raw.githubusercontent.com/hiddify/hiddify-app/refs/heads/main/test.configs/mahsa"
FALLBACK = [BASE + f"{op}/sub_{i}.txt" for op in ("mci", "mtn") for i in range(1, 5)]
SCHEMES = ("vmess://", "vless://", "trojan://", "ss://", "hysteria2://", "hy2://", "tuic://", "hysteria://")


def discover():
    try:
        txt = urllib.request.urlopen(MASTER, timeout=60).read().decode("utf-8", "ignore")
        urls = [l.strip() for l in txt.splitlines() if l.strip().startswith("http")]
        if urls:
            return urls
    except Exception as e:
        print("master list failed, using fallback:", e, file=sys.stderr)
    return FALLBACK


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


def load(url):
    raw = urllib.request.urlopen(url, timeout=60).read().strip()
    try:
        text = b64d(raw.decode()).decode("utf-8")
    except Exception:
        text = raw.decode("utf-8")
    return [l for l in text.splitlines() if l.strip().startswith(SCHEMES)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="Telegram: @vpnbaz")
    ap.add_argument("--out", default="vpnbaz")
    a = ap.parse_args()
    out = []
    for u in discover():
        try:
            lines = load(u)
        except Exception as e:
            print("skip", u, e, file=sys.stderr)
            continue
        print(u, len(lines), "configs")
        for l in lines:
            try:
                out.append(rename(l, a.name))
            except Exception as e:
                print("  bad line skipped:", e, file=sys.stderr)
    open(a.out, "w").write(base64.b64encode("\n".join(out).encode()).decode())
    print("total", len(out), "->", a.out)


if __name__ == "__main__":
    main()
