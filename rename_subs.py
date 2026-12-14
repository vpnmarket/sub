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
        flag = geo.get(line, "")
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
    """All IPs of a host name (IPv4 first); [] when it does not resolve."""
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        out = []
        for i in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP):
            ip = ipaddress.ip_address(i[4][0].split("%")[0])
            if ip not in out:
                out.append(ip)
        return sorted(out, key=lambda x: x.version)
    except Exception:
        return []


def front_domains(line, host):
    """Domains in the config (sni / Host header) that differ from the server address.
    Such a config may be sent through a CDN or a front domain, so the address IP is not the exit country.
    REALITY, hysteria2 and tuic always talk to the address directly, so they never count as fronted."""
    try:
        scheme = line.split("://", 1)[0]
        if scheme in ("hysteria2", "hy2", "hysteria", "tuic"):
            return set()
        if scheme == "vmess":
            j = json.loads(b64d(line[8:]).decode("utf-8"))
            vals = [j.get("host", ""), j.get("sni", "")]
        else:
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(line.split("#", 1)[0]).query)
            if q.get("security", [""])[0].lower() == "reality":
                return set()
            vals = [q.get("sni", [""])[0], q.get("host", [""])[0]]
        doms = set()
        for v in vals:
            for d in str(v).split(","):
                d = d.strip().lower().rstrip(".")
                if d and d != (host or "").lower():
                    doms.add(d)
        return doms
    except Exception:
        return set()


def same_net(a, b):
    if a.version != b.version:
        return False
    if a == b:
        return True
    shift = 8 if a.version == 4 else 80  # same /24 (v4) or /48 (v6)
    bits = 32 if a.version == 4 else 128
    return (int(a) >> shift) == (int(b) >> shift) and shift < bits


def geo_flags(lines, db=None, cf_nets=None, resolver=resolve, deadline=150):
    """{config line: flag} for servers whose own name has no flag, only when the country is certain:
    the server is reached directly (not behind Cloudflare or a front domain). Never raises."""
    try:
        cands = []
        for l in lines:
            if find_flag(l):
                continue
            h = host_of(l)
            if h:
                cands.append((l, h, front_domains(l, h)))
        if not cands:
            return {}
        db = db or load_geo()
        if not db:
            return {}
        cf_nets = cf_nets if cf_nets is not None else load_cloudflare()
        names = sorted({h for _, h, _ in cands} | {d for _, _, ds in cands for d in ds})
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=64)
        futs = {ex.submit(resolver, n): n for n in names}
        done, _ = concurrent.futures.wait(futs, timeout=deadline)
        ex.shutdown(wait=False, cancel_futures=True)
        res = {}
        for f in done:
            try:
                res[futs[f]] = list(f.result() or [])
            except Exception:
                res[futs[f]] = []
        in_cf = lambda ip: any(ip in n for n in cf_nets if n.version == ip.version)
        out, st = {}, {"cloudflare": 0, "fronted": 0, "unresolved": 0, "no country": 0}
        for l, h, doms in cands:
            ips = res.get(h) or []
            if not ips:
                st["unresolved"] += 1
                continue
            ip = ips[0]
            if in_cf(ip) or any(in_cf(x) for d in doms for x in res.get(d, [])):
                st["cloudflare"] += 1
                continue
            # a front domain must lead to the same machine as the address, otherwise it is a CDN / front
            if any(not any(same_net(x, y) for x in ips for y in res.get(d, [])) for d in doms):
                st["fronted"] += 1
                continue
            flag = cc_flag(geo_lookup(db, ip))
            if flag:
                out[l] = flag
            else:
                st["no country"] += 1
        print("geo flags:", len(out), "of", len(cands), "servers without a flag in their name;",
              "left without a flag:", st, file=sys.stderr)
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
