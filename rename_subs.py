#!/usr/bin/env python3
"""Build two base64 subscriptions with renamed servers:
   vpnbaz      <- Mahsa lists
   vpnbaz2     <- Patterniha Free-Configs
"""
import argparse, base64, re, sys, urllib.parse, urllib.request

BASE = "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/refs/heads/main/"
MASTER = "https://raw.githubusercontent.com/hiddify/hiddify-app/refs/heads/main/test.configs/mahsa"
FALLBACK = [BASE + f"{op}/sub_{i}.txt" for op in ("mci", "mtn") for i in range(1, 5)]
PATTERNIHA = ["https://raw.githubusercontent.com/patterniha/Free-Configs/main/configs.txt"]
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


def parse(raw):
    text = raw.strip().decode("utf-8", "ignore")
    if "://" not in text[:2000]:
        try:
            text = b64d(text).decode("utf-8")
        except Exception:
            pass
    return [l.strip() for l in text.splitlines() if l.strip().startswith(SCHEMES)]


def build(urls, name, out_file):
    out, seen = [], set()
    for u in urls:
        try:
            lines = parse(urllib.request.urlopen(u, timeout=60).read())
        except Exception as e:
            print("skip", u, e, file=sys.stderr)
            continue
        print(u, len(lines), "configs")
        for l in lines:
            try:
                r = rename(l, name)
            except Exception as e:
                print("  bad line skipped:", e, file=sys.stderr)
                continue
            if r not in seen:
                seen.add(r)
                out.append(r)
    if not out:
        print("no configs for", out_file, "- keeping old file", file=sys.stderr)
        return
    open(out_file, "w").write(base64.b64encode("\n".join(out).encode()).decode())
    print("total", len(out), "->", out_file)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="Telegram: @vpnbaz")
    a = ap.parse_args()
    build(discover(), a.name, "vpnbaz")
    build(PATTERNIHA, a.name, "vpnbaz2")


if __name__ == "__main__":
    main()
