from __future__ import annotations

import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter_typescript as tstypescript
from tree_sitter import Language, Node, Parser

TSX_LANGUAGE = Language(tstypescript.language_tsx())

FORBIDDEN_ANIMATED_PROPS = (
    "width",
    "height",
    "top",
    "left",
    "right",
    "bottom",
    "margin",
    "padding",
)


@dataclass
class VerificationResult:
    passed: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def check_motion_rules(tsx_code: str, runtime: str) -> list[str]:
    """Enforce GPU-composited animations, lifecycle cleanup, and reduced-motion guards."""
    errors: list[str] = []

    prop_pattern = re.compile(
        r"""(?:animate|initial|exit|whileHover|whileTap|whileInView|to|from|fromTo)\s*(?:=\s*\{\s*\{|[:(]\s*\{)[^}]*\b("""
        + "|".join(FORBIDDEN_ANIMATED_PROPS)
        + r""")\s*:""",
        re.DOTALL,
    )
    for match in prop_pattern.finditer(tsx_code):
        errors.append(
            f"Layout-thrashing animation property detected: '{match.group(1)}'. "
            "Use GPU-composited transform (x, y, scale, rotate) or opacity instead."
        )

    if runtime == "gsap" and "gsap." in tsx_code:
        if "useGSAP" not in tsx_code and "gsap.context" not in tsx_code:
            errors.append(
                "GSAP animations must be wrapped in useGSAP() or gsap.context() with ctx.revert() cleanup."
            )

    if runtime in ("framer-motion", "gsap"):
        has_a11y_guard = any(
            token in tsx_code
            for token in (
                "useReducedMotion",
                "prefers-reduced-motion",
                "matchMedia",
                "MotionConfig",
            )
        )
        if not has_a11y_guard:
            errors.append(
                "Missing reduced-motion accessibility guard (useReducedMotion / gsap.matchMedia / prefers-reduced-motion)."
            )
        else:
            rm_decl = re.search(r"const\s+(\w+)\s*=\s*useReducedMotion\s*\(\s*\)", tsx_code)
            if rm_decl:
                rm_var = rm_decl.group(1)
                if len(re.findall(rf"\b{re.escape(rm_var)}\b", tsx_code)) < 2:
                    errors.append(
                        f"'{rm_var}' is declared via useReducedMotion() but never applied to any motion prop."
                    )

    return errors


def check_contract_preservation(original_tsx: str, patched_tsx: str) -> list[str]:
    """Ensure exported component signatures and prop interfaces remain intact."""
    errors: list[str] = []

    export_pattern = re.compile(
        r"export\s+(?:default\s+)?(?:function|const)\s+([A-Z][A-Za-z0-9_]*)"
    )
    original_exports = set(export_pattern.findall(original_tsx))
    patched_exports = set(export_pattern.findall(patched_tsx))

    missing_exports = original_exports - patched_exports
    if missing_exports:
        errors.append(f"Removed exported component(s): {', '.join(sorted(missing_exports))}")

    interface_pattern = re.compile(r"(?:interface|type)\s+([A-Z][A-Za-z0-9_]*Props)\b")
    original_props = set(interface_pattern.findall(original_tsx))
    patched_props = set(interface_pattern.findall(patched_tsx))

    missing_props = original_props - patched_props
    if missing_props:
        errors.append(f"Removed Props type definition(s): {', '.join(sorted(missing_props))}")

    return errors


def _collect_jsx_texts(tsx_code: str) -> Counter[str]:
    """Extract normalized non-empty JSX text literals using Tree-sitter."""
    source_bytes = tsx_code.encode("utf-8")
    tree = Parser(TSX_LANGUAGE).parse(source_bytes)
    counts: Counter[str] = Counter()

    def _walk(node: Node) -> None:
        if node.type == "jsx_text":
            txt = " ".join(
                source_bytes[node.start_byte : node.end_byte]
                .decode("utf-8", errors="replace")
                .split()
            )
            if len(txt) >= 3:
                counts[txt] += 1
        for child in node.children:
            _walk(child)

    _walk(tree.root_node)
    return counts


def check_jsx_structure_preservation(original_tsx: str, patched_tsx: str) -> list[str]:
    """Ensure JSX text nodes were neither dropped nor duplicated during upgrade."""
    errors: list[str] = []
    orig_texts = _collect_jsx_texts(original_tsx)
    patched_texts = _collect_jsx_texts(patched_tsx)

    full_patched = " ".join(patched_texts.elements())
    full_orig = " ".join(orig_texts.elements())
    compact_patched = "".join(patched_texts.elements()).replace(" ", "")
    compact_orig = "".join(orig_texts.elements()).replace(" ", "")

    dropped = [
        txt for txt, cnt in orig_texts.items()
        if patched_texts[txt] < cnt
        and full_patched.count(txt) < full_orig.count(txt)
        and compact_patched.count(txt.replace(" ", "")) < compact_orig.count(txt.replace(" ", ""))
    ]
    duplicated = [
        txt for txt, cnt in patched_texts.items()
        if cnt > orig_texts[txt]
        and full_patched.count(txt) > full_orig.count(txt)
    ]

    if dropped:
        sample = ", ".join(f"'{t}'" for t in dropped[:4])
        errors.append(f"JSX text/elements were removed during upgrade: {sample}. Preserve all existing copy.")
    if duplicated:
        sample = ", ".join(f"'{t}'" for t in duplicated[:4])
        errors.append(f"JSX text/subtree was duplicated during upgrade: {sample}. Do not duplicate existing sections.")

    return errors


def check_tsc_syntax(patched_tsx: str, tsc_bin: str | None = None, project_root: str | None = None) -> list[str]:
    """Run TypeScript compiler check on standalone TSX if tsc is available."""
    if not tsc_bin:
        return []

    tmp_dir_ctx = tempfile.TemporaryDirectory(dir=project_root) if project_root else tempfile.TemporaryDirectory()
    with tmp_dir_ctx as tmpdir:
        tmp_file = Path(tmpdir) / "Component.tsx"
        tmp_file.write_text(patched_tsx, encoding="utf-8")
        proc = subprocess.run(
            [tsc_bin, "--noEmit", "--jsx", "react-jsx", "--target", "ES2022", "--moduleResolution", "bundler", str(tmp_file)],
            capture_output=True,
            text=True,
            cwd=project_root or None,
            timeout=15,
        )
        if proc.returncode != 0:
            real_errors = [
                line.strip()
                for line in proc.stdout.splitlines()
                if "TS2307" not in line and line.strip()
            ]
            return real_errors[:5]
    return []



NON_INTERACTIVE_MOTION_TAGS = {
    "motion.circle",
    "motion.svg",
    "motion.path",
    "motion.rect",
    "motion.line",
    "motion.header",
    "motion.footer",
    "motion.section",
    "motion.main",
    "motion.nav",
    "motion.ul",
    "motion.ol",
    "motion.p",
    "motion.h1",
    "motion.h2",
    "motion.h3",
    "motion.h4",
    "motion.h5",
    "motion.h6",
}


HTML_PROMOTABLE_TAGS = {
    "div", "span", "p", "a", "button",
    "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "header", "footer", "nav", "main", "aside",
    "ul", "ol", "li", "img",
}

MOTION_ONLY_PROPS = {
    "whileHover", "whileTap", "whileInView", "initial", "animate", "exit", "variants", "viewport",
}


def sanitize_motion_output(tsx_code: str) -> str:
    # Fix <motion.div className="X" ...><Link to="Y">...</Link></motion.div> -> preserve button flex layout on <Link>
    tsx_code = re.sub(
        r'<motion\.div\b([^>]*?)\bclassName=(["\'][^"\']+["\'])([^>]*)>\s*<Link\b(?![^>]*\bclassName=)([^>]*)>(.*?)</Link>\s*</motion\.div>',
        r'<motion.span className="inline-flex"\1\3><Link className=\2\4>\5</Link></motion.span>',
        tsx_code,
        flags=re.DOTALL,
    )
    """Deterministically clean JSX comments, promote plain HTML tags with motion props, and narrow Framer Motion types."""
    # 1. Strip invalid HTML comments <!-- ... --> inside JSX & collapse doubled em-dashes
    tsx_code = re.sub(r"<!--.*?-->", "", tsx_code, flags=re.DOTALL)
    tsx_code = re.sub(r"—+\s*", "—", tsx_code)
    # Remove misplaced `viewport: { ... }` nested inside `transition={{ ... }}`
    tsx_code = re.sub(r",\s*viewport\s*:\s*\{[^{}]*\}", "", tsx_code)

    source_bytes = tsx_code.encode("utf-8")
    tree = Parser(TSX_LANGUAGE).parse(source_bytes)
    edits: list[tuple[int, int, bytes]] = []

    def _walk(node: Node) -> None:
        if node.type == "jsx_element":
            open_tag = next((c for c in node.children if c.type == "jsx_opening_element"), None)
            close_tag = next((c for c in node.children if c.type == "jsx_closing_element"), None)
            if open_tag is not None:
                name_node = open_tag.child_by_field_name("name")
                tag_name = (
                    source_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="replace")
                    if name_node
                    else ""
                )
                attrs = [c for c in open_tag.children if c.type == "jsx_attribute"]
                attr_names = {
                    source_bytes[a.children[0].start_byte : a.children[0].end_byte].decode("utf-8", errors="replace")
                    for a in attrs
                    if a.children
                }
                # Promote plain HTML tag (<p initial={...}>) -> (<motion.p initial={...}>)
                if tag_name in HTML_PROMOTABLE_TAGS and (attr_names & MOTION_ONLY_PROPS) and name_node is not None:
                    promoted = f"motion.{tag_name}".encode("utf-8")
                    edits.append((name_node.start_byte, name_node.end_byte, promoted))
                    if close_tag is not None:
                        close_name = close_tag.child_by_field_name("name")
                        if close_name is not None:
                            edits.append((close_name.start_byte, close_name.end_byte, promoted))
                    tag_name = f"motion.{tag_name}"
                # Also align mismatched closing tag (<motion.h2 ...> ... </h2> -> </motion.h2>)
                elif tag_name.startswith("motion.") and close_tag is not None:
                    close_name = close_tag.child_by_field_name("name")
                    if close_name is not None:
                        close_str = source_bytes[close_name.start_byte : close_name.end_byte].decode("utf-8", errors="replace")
                        if close_str == tag_name.split(".", 1)[1]:
                            edits.append((close_name.start_byte, close_name.end_byte, tag_name.encode("utf-8")))

                for attr in attrs:
                    aname = (
                        source_bytes[attr.children[0].start_byte : attr.children[0].end_byte].decode("utf-8", errors="replace")
                        if attr.children
                        else ""
                    )
                    if tag_name in NON_INTERACTIVE_MOTION_TAGS and aname in ("whileHover", "whileTap"):
                        start_b = attr.start_byte
                        while start_b > 0 and source_bytes[start_b - 1 : start_b] in (b" ", b"\t"):
                            start_b -= 1
                        edits.append((start_b, attr.end_byte, b""))
                    elif tag_name == "Link" and (aname in MOTION_ONLY_PROPS or aname == "transition"):
                        start_b = attr.start_byte
                        while start_b > 0 and source_bytes[start_b - 1 : start_b] in (b" ", b"\t"):
                            start_b -= 1
                        edits.append((start_b, attr.end_byte, b""))

        elif node.type == "jsx_self_closing_element":
            name_node = node.child_by_field_name("name")
            tag_name = (
                source_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="replace")
                if name_node
                else ""
            )
            attrs = [c for c in node.children if c.type == "jsx_attribute"]
            attr_names = {
                source_bytes[a.children[0].start_byte : a.children[0].end_byte].decode("utf-8", errors="replace")
                for a in attrs
                if a.children
            }
            if tag_name in HTML_PROMOTABLE_TAGS and (attr_names & MOTION_ONLY_PROPS) and name_node is not None:
                edits.append((name_node.start_byte, name_node.end_byte, f"motion.{tag_name}".encode("utf-8")))
                tag_name = f"motion.{tag_name}"
            for attr in attrs:
                aname = (
                    source_bytes[attr.children[0].start_byte : attr.children[0].end_byte].decode("utf-8", errors="replace")
                    if attr.children
                    else ""
                )
                if tag_name in NON_INTERACTIVE_MOTION_TAGS and aname in ("whileHover", "whileTap"):
                    start_b = attr.start_byte
                    while start_b > 0 and source_bytes[start_b - 1 : start_b] in (b" ", b"\t"):
                        start_b -= 1
                    edits.append((start_b, attr.end_byte, b""))

        for child in node.children:
            _walk(child)

    _walk(tree.root_node)

    cleaned = bytearray(source_bytes)
    for start_b, end_b, replacement in sorted(edits, key=lambda x: x[0], reverse=True):
        cleaned[start_b:end_b] = replacement

    result = cleaned.decode("utf-8", errors="replace")
    result = re.sub(
        r'(\bease\s*:\s*["\'](?:easeIn|easeOut|easeInOut|linear|circIn|circOut|circInOut|backIn|backOut|backInOut|anticipate)["\'])(?!\s+as\s+const)',
        r'\1 as const',
        result,
    )
    # Auto-wire `initial={{ ... }}` -> `initial={reducedMotion ? false : { ... }}` if reducedMotion is declared
    rm_match = re.search(r"const\s+(\w+)\s*=\s*useReducedMotion\s*\(\s*\)", result)
    if rm_match:
        rm_var = rm_match.group(1)
        result = re.sub(
            r"\binitial=\{\s*(\{[^{}]*\})\s*\}",
            rf"initial={{{rm_var} ? false : \1}}",
            result,
        )

    # Normalize `!reducedMotion && { ... }` to TS-safe `!reducedMotion ? { ... } : undefined`
    result = re.sub(
        r'\{\s*!\s*(\w+)\s*&&\s*(\{[^{}]*\})\s*\}',
        r'{!\1 ? \2 : undefined}',
        result,
    )
    # Normalize `!reducedMotion && { ... }` to TS-safe `!reducedMotion ? { ... } : undefined`
    result = re.sub(
        r'\{\s*!\s*(\w+)\s*&&\s*(\{[^{}]*\})\s*\}',
        r'{!\1 ? \2 : undefined}',
        result,
    )
    return result


def verify_patch(
    original_tsx: str,
    patched_tsx: str,
    runtime: str,
    tsc_bin: str | None = None,
    project_root: str | None = None,
) -> VerificationResult:
    errors: list[str] = []
    errors.extend(check_contract_preservation(original_tsx, patched_tsx))
    errors.extend(check_jsx_structure_preservation(original_tsx, patched_tsx))
    errors.extend(check_motion_rules(patched_tsx, runtime))
    errors.extend(check_tsc_syntax(patched_tsx, tsc_bin=tsc_bin, project_root=project_root))
    return VerificationResult(passed=len(errors) == 0, errors=errors)
