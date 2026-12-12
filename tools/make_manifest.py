"""6.8.3：生成在线升级用的版本清单 latest.json（和 exe 一起作为附件发到 GitHub Releases）。

用法：
  python tools/make_manifest.py --exe dist/PC_Resource_Monitor_Beta6.8.3.exe [--version 6.8.3] [--out latest.json]

- 版本号默认从 config.py 读取；更新内容取自 更新记录.md 里“## Beta <版本>”这一节。
- 下载地址：https://github.com/<仓库>/releases/download/v<版本>/<exe 文件名>
- 主程序读取 https://github.com/<仓库>/releases/latest/download/latest.json，所以发布时不要勾选 Pre-release。
"""
import argparse, datetime, hashlib, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def notes_for(version, path=os.path.join(ROOT, "更新记录.md")):
    try:
        text = open(path, encoding="utf-8").read()
    except OSError:
        return ""
    m = re.search(r"^## Beta %s\b.*?$(.*?)(?=^---\s*$|^## Beta |\Z)" % re.escape(version), text, re.M | re.S)
    if not m:
        return ""
    title = re.search(r"^## Beta %s\b(.*)$" % re.escape(version), text, re.M).group(1).strip()
    return (title + "\n" + m.group(1)).strip()


def build(exe, version, repo, date=None):
    h = hashlib.sha256()
    with open(exe, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    name = os.path.basename(exe)
    return dict(version=version, date=date or datetime.date.today().isoformat(),
                url=f"https://github.com/{repo}/releases/download/v{version}/{name}",
                sha256=h.hexdigest(), size=os.path.getsize(exe),
                page=f"https://github.com/{repo}/releases/tag/v{version}", notes=notes_for(version))


def main():
    from config import APP_VERSION, UPDATE_REPO
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", required=True)
    ap.add_argument("--version", default=APP_VERSION)
    ap.add_argument("--repo", default=UPDATE_REPO)
    ap.add_argument("--out", default="latest.json")
    a = ap.parse_args()
    m = build(a.exe, a.version, a.repo)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    print("已生成", a.out, m["version"], m["sha256"], m["size"], "字节", "更新内容", len(m["notes"]), "字")


if __name__ == "__main__":
    main()
