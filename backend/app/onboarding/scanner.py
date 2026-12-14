"""Read-only scan of an application's source folder. Looks at file NAMES, manifests and route declarations only.
It never reads .env files, keys or certificates, never executes anything, and strips credentials from the git remote."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "env", "__pycache__", ".next", "dist", "build", "target", "bin", "obj",
             ".pytest_cache", ".idea", ".vscode", "data", "reports", ".deepeval", "site-packages", "coverage", ".mypy_cache",
             "_history", "test-results", ".playwright-mcp", "vendor"}
SECRET_SUFFIX = (".pem", ".key", ".pfx", ".p12", ".jks", ".keystore")
SECRET_NAMES = {".env", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "credentials", "secrets.json"}
LANG = {".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".java": "Java",
        ".kt": "Kotlin", ".cs": "C#", ".go": "Go", ".rb": "Ruby", ".php": "PHP"}
TEST_DIR_NAMES = {"tests", "test", "__tests__", "e2e", "spec", "specs", "cypress", "playwright", "integration"}
MAX_FILES, MAX_READ = 4000, 200_000

_ROUTE_PATTERNS = [
    (re.compile(r"@\w+\.route\(\s*['\"]([^'\"]+)['\"](?:[^)]*methods\s*=\s*\[([^\]]+)\])?"), "flask"),
    (re.compile(r"@\w+\.(get|post|put|delete|patch)\(\s*['\"]([^'\"]+)['\"]", re.I), "decorator"),
    (re.compile(r"\b(?:app|router)\.(get|post|put|delete|patch)\(\s*['\"`]([^'\"`]+)['\"`]", re.I), "express"),
    (re.compile(r"@(Get|Post|Put|Delete|Patch)Mapping\(\s*(?:value\s*=\s*)?[\"']([^\"']+)[\"']"), "spring"),
]


def _skip(p: Path) -> bool:
    n = p.name.lower()
    return n in SECRET_NAMES or n.endswith(SECRET_SUFFIX) or (n.startswith(".env") and not n.endswith((".example", ".sample", ".template")))


def _read(p: Path) -> str:
    if _skip(p):
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="ignore")[:MAX_READ]
    except OSError:
        return ""


def _walk(root: Path):
    n = 0
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for e in entries:
            if e.is_dir():
                if e.name not in SKIP_DIRS and not e.name.startswith(".") or e.name in (".github",):
                    stack.append(e)
            elif e.is_file():
                n += 1
                if n > MAX_FILES:
                    return
                yield e


def _git(root: Path) -> dict:
    out = {"remote": "", "branch": ""}
    cfg = root / ".git" / "config"
    if cfg.exists():
        m = re.search(r"\[remote \"origin\"\][^\[]*?url\s*=\s*(\S+)", _read(cfg))
        if m:
            out["remote"] = re.sub(r"(https?://)[^@/\s]+@", r"\1", m.group(1))        # drop user:token@
    head = root / ".git" / "HEAD"
    if head.exists():
        m = re.search(r"refs/heads/(\S+)", _read(head))
        out["branch"] = m.group(1) if m else ""
    return out


def _module_name(root: Path, f: Path) -> str:
    return ".".join(f.relative_to(root).with_suffix("").parts)


def scan(path: str) -> dict:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"folder not found: {path}")
    langs: Counter = Counter()
    files = [f for f in _walk(root)]
    for f in files:
        if f.suffix in LANG:
            langs[LANG[f.suffix]] += 1
    rel = lambda f: str(f.relative_to(root)).replace("\\", "/")  # noqa: E731

    frameworks: list[str] = []
    tests: list[str] = []
    commands = {"install": "", "build": "", "start": "", "test": ""}
    manifests = [rel(f) for f in files if f.name in ("requirements.txt", "pyproject.toml", "package.json", "pom.xml", "build.gradle",
                                                    "build.gradle.kts", "Dockerfile", "docker-compose.yml") or f.suffix in (".csproj", ".sln")]

    def add(lst: list[str], v: str) -> None:
        if v not in lst:
            lst.append(v)

    pyfiles = [f for f in files if f.suffix == ".py"]
    py_text = "\n".join(_read(f) for f in (root / n for n in ("requirements.txt", "pyproject.toml") if (root / n).exists()))
    low = py_text.lower()
    for key, label, is_test in [("fastapi", "FastAPI", 0), ("flask", "Flask", 0), ("django", "Django", 0), ("pytest", "pytest", 1),
                                ("playwright", "Playwright", 1), ("selenium", "Selenium", 1), ("robotframework", "Robot Framework", 1),
                                ("behave", "Behave", 1)]:
        if key in low:
            add(tests if is_test else frameworks, label)
    if (root / "requirements.txt").exists() or (root / "pyproject.toml").exists():
        commands["install"] = "pip install -r requirements.txt" if (root / "requirements.txt").exists() else "pip install -e ."
        if "pytest" in low or (root / "pytest.ini").exists():
            commands["test"] = "pytest"
    if "FastAPI" in frameworks or "Flask" in frameworks:
        for f in pyfiles:
            t = _read(f)
            if "FastAPI(" in t and "FastAPI" in frameworks:
                commands["start"] = f"uvicorn {_module_name(root, f)}:app"
                break
            if "Flask(" in t and "Flask" in frameworks:
                commands["start"] = f"flask --app {_module_name(root, f)} run"
                break

    pkg = root / "package.json"
    if pkg.exists():
        try:
            j = json.loads(_read(pkg) or "{}")
        except Exception:
            j = {}
        deps = {**(j.get("dependencies") or {}), **(j.get("devDependencies") or {})}
        for key, label, is_test in [("next", "Next.js", 0), ("react", "React", 0), ("vue", "Vue", 0), ("@angular/core", "Angular", 0),
                                    ("express", "Express", 0), ("@playwright/test", "Playwright", 1), ("cypress", "Cypress", 1),
                                    ("jest", "Jest", 1), ("mocha", "Mocha", 1), ("webdriverio", "WebdriverIO", 1), ("vitest", "Vitest", 1)]:
            if key in deps:
                add(tests if is_test else frameworks, label)
        sc = j.get("scripts") or {}
        commands["install"] = commands["install"] or "npm install"
        commands["build"] = "npm run build" if "build" in sc else ""
        commands["start"] = commands["start"] or ("npm start" if "start" in sc else "npm run dev" if "dev" in sc else "")
        commands["test"] = commands["test"] or ("npm test" if "test" in sc else "")
    if (root / "pom.xml").exists():
        t = _read(root / "pom.xml").lower()
        if "spring-boot" in t:
            add(frameworks, "Spring Boot")
            commands["start"] = commands["start"] or "mvn spring-boot:run"
        for key, label in [("junit", "JUnit"), ("testng", "TestNG"), ("selenium", "Selenium"), ("rest-assured", "REST Assured")]:
            if key in t:
                add(tests, label)
        commands.update({"install": commands["install"] or "mvn install -DskipTests", "build": "mvn package", "test": commands["test"] or "mvn test"})
    if (root / "build.gradle").exists() or (root / "build.gradle.kts").exists():
        commands.update({"build": "./gradlew build", "test": commands["test"] or "./gradlew test"})
    if any(f.suffix == ".csproj" for f in files):
        add(frameworks, ".NET")
        commands.update({"install": "dotnet restore", "build": "dotnet build", "start": commands["start"] or "dotnet run",
                         "test": commands["test"] or "dotnet test"})

    routes, pages = [], []
    for f in [x for x in files if x.suffix in (".py", ".js", ".ts", ".java", ".kt")][:300]:
        if any(part in TEST_DIR_NAMES for part in f.relative_to(root).parts[:-1]):
            continue
        t = _read(f)
        for pat, kind in _ROUTE_PATTERNS:
            for m in pat.finditer(t):
                if kind == "flask":
                    path_, methods = m.group(1), (m.group(2) or "GET").replace("'", "").replace('"', "").replace(" ", "")
                else:
                    methods, path_ = m.group(1).upper(), m.group(2)
                routes.append({"method": methods, "path": path_, "file": rel(f)})
        if len(routes) > 400:
            break
    for f in files:
        parts = f.relative_to(root).parts
        if f.name in ("page.tsx", "page.jsx", "page.js") and "app" in parts:
            segs = [s for s in parts[parts.index("app") + 1:-1] if not (s.startswith("(") and s.endswith(")"))]
            pages.append("/" + "/".join(segs))
        elif "pages" in parts and f.suffix in (".tsx", ".jsx", ".js") and not f.name.startswith("_"):
            seg = "/".join(parts[parts.index("pages") + 1:])
            pages.append("/" + re.sub(r"(/index)?\.(tsx|jsx|js)$", "", seg))

    def _dir_modules(base: Path) -> list[dict]:
        out = []
        for d in sorted(p for p in base.iterdir() if p.is_dir() and p.name not in SKIP_DIRS and not p.name.startswith((".", "_"))):
            n = sum(1 for f in files if f.suffix in LANG and d in f.parents)
            if n:
                out.append({"name": d.name, "path": rel(d), "files": n})
        return out

    base_dirs = [d for d in ("src", "app", "backend/app", "lib", "packages", "services") if (root / d).is_dir()]
    mroot = root / base_dirs[0] if base_dirs else root
    modules = _dir_modules(mroot)
    if not modules:
        direct = sorted(p for p in mroot.iterdir() if p.is_file() and p.suffix in LANG and not p.name.startswith("_"))
        if direct and (len(direct) <= 15 or mroot == root):
            modules = [{"name": f.stem, "path": rel(f), "files": 1} for f in direct[:15]]
        elif direct:
            modules = [{"name": mroot.name, "path": rel(mroot), "files": len(direct)}]
        elif mroot != root:
            modules = _dir_modules(root)

    test_dirs = sorted({rel(f.parent) if f.parent != root else "." for f in files if any(
        part in TEST_DIR_NAMES for part in f.relative_to(root).parts[:-1]) and f.suffix in LANG})
    test_dirs = sorted({"/".join(d.split("/")[:next((i + 1 for i, s in enumerate(d.split("/")) if s in TEST_DIR_NAMES), len(d.split("/")))]) for d in test_dirs})
    ci = [rel(f) for f in files if f.name in ("Jenkinsfile", "azure-pipelines.yml", ".gitlab-ci.yml")
          or (".github" in f.parts and "workflows" in f.parts and f.suffix in (".yml", ".yaml"))]
    env_vars: list[str] = []
    for n in (".env.example", ".env.sample", ".env.template"):
        if (root / n).exists():
            env_vars += [m.group(1) for m in re.finditer(r"^\s*([A-Z][A-Z0-9_]+)\s*=", _read(root / n), re.M)]

    port = ""
    blob = " ".join(commands.values())
    for f in pyfiles[:50]:
        m = re.search(r"port\s*=\s*(\d{4,5})", _read(f))
        if m:
            port = m.group(1)
            break
    if not port:
        m = re.search(r"--port[ =](\d{4,5})|-p (\d{4,5})", blob)
        port = (m.group(1) or m.group(2)) if m else ""
    if not port:
        port = ("8000" if "FastAPI" in frameworks else "5000" if "Flask" in frameworks else "3000" if ({"Next.js", "React", "Express"} & set(frameworks))
                else "8080" if "Spring Boot" in frameworks else "5000" if ".NET" in frameworks else "")

    uniq_routes = {(r["method"], r["path"]): r for r in routes}
    facts = {"languages": sorted(langs), "frameworks": sorted(frameworks), "tests": sorted(tests), "commands": commands,
             "modules": sorted(m["name"] for m in modules), "routes": sorted(f"{k[0]} {k[1]}" for k in uniq_routes),
             "pages": sorted(set(pages)), "ci": sorted(ci)}
    return {"path": str(root), "files": len(files), "languages": dict(langs.most_common()), "frameworks": frameworks,
            "test_frameworks": tests, "commands": commands, "manifests": manifests, "routes": list(uniq_routes.values())[:150],
            "pages": sorted(set(pages))[:60], "modules": modules, "test_dirs": test_dirs, "ci_files": ci, "env_vars": env_vars[:60],
            "git": _git(root), "port": port, "facts_hash": hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:16],
            "facts": facts}
