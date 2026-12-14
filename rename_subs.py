#!/usr/bin/env python3
"""Build two base64 subscriptions with renamed servers:
   vpnbaz      <- Mahsa lists
   vpnbaz2     <- Patterniha Free-Configs
"""
import argparse, base64, bisect, concurrent.futures, ipaddress, json, re, socket, sys, urllib.parse, urllib.request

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


FLAG_RE = re.compile("[\U0001F1E6-\U0001F1FF]{2}")


def find_flag(line):
    """The country flag that the original name already carries ('' when there is none)."""
    try:
        if line.startswith("vmess://"):
            txt = b64d(line[8:]).decode("utf-8")
            m = re.search(r'"ps"\s*:\s*"((?:\\.|[^"\\])*)"', txt)
            src = m.group(1) if m else ""
            try:
                src = json.loads('"%s"' % src)
            except Exception:
                pass
        else:
            src = urllib.parse.unquote(line.split("#", 1)[1]) if "#" in line else ""
        f = FLAG_RE.search(src)
        return f.group(0) if f else ""
    except Exception:
        return ""


def host_of(line):
    """The server address (host name or IP) of a config line, or None."""
    try:
        if line.startswith("vmess://"):
            return json.loads(b64d(line[8:]).decode("utf-8")).get("add")
        rest = line.split("://", 1)[1].split("#", 1)[0]
        if line.startswith("ss://"):
            main = rest.split("?", 1)[0]
            if "@" not in main:
                rest = b64d(main).decode("utf-8")  # method:password@host:port
        return urllib.parse.urlsplit("x://" + rest).hostname
    except Exception:
        return None


def rename(line, name, geo=None):
    line = line.strip()
    flag = find_flag(line)
    if not flag and geo:
        flag = geo.get(host_of(line), "")
    label = (flag + " " + name) if flag else name
    if line.startswith("vmess://"):
        txt = b64d(line[8:]).decode("utf-8")
        new = re.sub(r'"ps"\s*:\s*"(?:\\.|[^"\\])*"', lambda m: '"ps": "%s"' % label, txt, count=1)
        return "vmess://" + base64.b64encode(new.encode("utf-8")).decode()
    base = line.split("#", 1)[0]
    return base + "#" + urllib.parse.quote(label, safe="")


# ---- country from the server IP (only for servers whose own name has no flag) ----
GEO_URLS = [
    ("https://github.com/sapics/ip-location-db/releases/download/latest/geolite2-country-ipv4.csv",
     "https://github.com/sapics/ip-location-db/releases/download/latest/geolite2-country-ipv6.csv"),
    ("https://github.com/sapics/ip-location-db/releases/download/latest/dbip-country-ipv4.csv",
     "https://github.com/sapics/ip-location-db/releases/download/latest/dbip-country-ipv6.csv"),
]
# Cloudflare front servers: the IP says nothing about where the real server is, so no flag from the IP
CF_FALLBACK = ["173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
               "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
               "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
               "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
               "2a06:98c0::/29", "2c0f:f248::/32"]


def cc_flag(cc):
    cc = (cc or "").strip().upper()
    if len(cc) != 2 or not cc.isalpha():
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in cc)


def parse_geo(text, version):
    """CSV 'start_ip,end_ip,country' -> (starts, ends, countries), sorted by start."""
    rows = []
    for ln in text.splitlines():
        parts = ln.strip().split(",")
        if len(parts) < 3:
            continue
        try:
            a, b = ipaddress.ip_address(parts[0].strip()), ipaddress.ip_address(parts[1].strip())
        except ValueError:
            continue
        if a.version != version:
            continue
        rows.append((int(a), int(b), parts[2].strip()))
    rows.sort()
    return [r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows]


def geo_lookup(db, ip):
    starts, ends, ccs = db[ip.version]
    i = bisect.bisect_right(starts, int(ip)) - 1
    if i >= 0 and int(ip) <= ends[i]:
        return ccs[i]
    return ""


def load_geo():
    for u4, u6 in GEO_URLS:
        try:
            t4 = urllib.request.urlopen(u4, timeout=120).read().decode("utf-8", "ignore")
            t6 = urllib.request.urlopen(u6, timeout=120).read().decode("utf-8", "ignore")
            db = {4: parse_geo(t4, 4), 6: parse_geo(t6, 6)}
            if len(db[4][0]) > 1000:
                return db
        except Exception as e:
            print("geo database failed:", u4, e, file=sys.stderr)
    return None


def load_cloudflare():
    nets = []
    for u in ("https://www.cloudflare.com/ips-v4", "https://www.cloudflare.com/ips-v6"):
        try:
            for ln in urllib.request.urlopen(u, timeout=30).read().decode().split():
                nets.append(ipaddress.ip_network(ln.strip()))
        except Exception:
            nets = []
            break
    return nets or [ipaddress.ip_network(n) for n in CF_FALLBACK]


def resolve(host):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
        ips = [ipaddress.ip_address(i[4][0]) for i in infos]
        v4 = [x for x in ips if x.version == 4]
        return (v4 or ips)[0]
    except Exception:
        return None


def geo_flags(lines, db=None, cf_nets=None, resolver=resolve, deadline=150):
    """{host: flag} for servers whose own name has no flag. Never raises: on any problem it returns less."""
    try:
        hosts = sorted({host_of(l) for l in lines if not find_flag(l)} - {None, ""})
        if not hosts:
            return {}
        db = db or load_geo()
        if not db:
            return {}
        cf_nets = cf_nets if cf_nets is not None else load_cloudflare()
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=64)
        futs = {ex.submit(resolver, h): h for h in hosts}
        done, _ = concurrent.futures.wait(futs, timeout=deadline)
        ex.shutdown(wait=False, cancel_futures=True)
        out = {}
        for f in done:
            try:
                ip = f.result()
            except Exception:
                continue
            if ip is None or any(ip in n for n in cf_nets if n.version == ip.version):
                continue
            flag = cc_flag(geo_lookup(db, ip))
            if flag:
                out[futs[f]] = flag
        print("geo flags:", len(out), "of", len(hosts), "servers without a flag in their name", file=sys.stderr)
        return out
    except Exception as e:
        print("geo skipped:", e, file=sys.stderr)
        return {}


def parse(raw):
    text = raw.strip().decode("utf-8", "ignore")
    if "://" not in text[:2000]:
        try:
            text = b64d(text).decode("utf-8")
        except Exception:
            pass
    return [l.strip() for l in text.splitlines() if l.strip().startswith(SCHEMES)]


def build(urls, name, out_file, use_geo=True):
    out, seen, all_lines = [], set(), []
    for u in urls:
        try:
            lines = parse(urllib.request.urlopen(u, timeout=60).read())
        except Exception as e:
            print("skip", u, e, file=sys.stderr)
            continue
        print(u, len(lines), "configs")
        all_lines.extend(lines)
    geo = geo_flags(all_lines) if use_geo else {}
    for l in all_lines:
        try:
            r = rename(l, name, geo)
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
    ap.add_argument("--only", default="all", choices=["all", "mahsa", "patterniha"])
    ap.add_argument("--no-geo", action="store_true", help="do not look up countries from server IPs")
    a = ap.parse_args()
    if a.only in ("all", "mahsa"):
        build(discover(), a.name, "vpnbaz", not a.no_geo)
    if a.only in ("all", "patterniha"):
        build(PATTERNIHA, a.name, "vpnbaz2", not a.no_geo)


if __name__ == "__main__":
    main()
