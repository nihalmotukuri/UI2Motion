from __future__ import annotations

from ui2motion.verifier import sanitize_motion_output, verify_patch


def test_sanitize_strips_hover_from_static_and_link() -> None:
    dirty = """
import { motion } from 'framer-motion';
import { Link } from 'react-router-dom';

export function Card() {
  return (
    <motion.header whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }}>
      <motion.circle cx="14" cy="14" r="12" whileHover={{ scale: 1.05 }} />
      <Link to="/app" whileHover={{ y: -2 }} className="cta">Open</Link>
      <motion.button whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }}>Click</motion.button>
    </motion.header>
  );
}
"""
    cleaned = sanitize_motion_output(dirty)
    assert '<motion.header>' in cleaned
    assert 'whileHover={{ scale: 1.05 }}' not in cleaned
    assert '<Link to="/app" className="cta">Open</Link>' in cleaned
    assert '<motion.button whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }}>Click</motion.button>' in cleaned


def test_verify_patch_blocks_layout_props_and_missing_a11y() -> None:
    orig = "export function Box() { return <div>Hello world</div>; }"
    bad = """
import { motion } from 'framer-motion';
export function Box() { return <motion.div animate={{ width: 200 }}>Hello world</motion.div>; }
"""
    res = verify_patch(orig, bad, runtime="framer-motion")
    assert not res.passed
    assert any("Layout-thrashing" in e for e in res.errors)
    assert any("reduced-motion" in e for e in res.errors)


def test_verify_patch_blocks_dropped_or_duplicated_copy() -> None:
    orig = "export function Hero() { return <section><h1>Build faster</h1><p>Ship clean UI</p></section>; }"
    dup = """
import { motion, useReducedMotion } from 'framer-motion';
export function Hero() {
  const r = useReducedMotion();
  return <section><motion.h1 animate={{ opacity: r ? 1 : 1 }}>Build faster</motion.h1><h1>Build faster</h1></section>;
}
"""
    res = verify_patch(orig, dup, runtime="framer-motion")
    assert not res.passed
    assert any("removed" in e for e in res.errors)
    assert any("duplicated" in e for e in res.errors)


def test_verify_patch_allows_inline_span_split_and_fixes_link_wrapper() -> None:
    orig = """
import { Link } from 'react-router-dom';
export function Hero() {
  return (
    <section>
      <p>Your tasks, notes, and next good idea—together in a space.</p>
      <Link to="/signup" className="skald-button">Get started</Link>
    </section>
  );
}
"""
    raw_patched = """
import { motion, useReducedMotion } from 'framer-motion';
import { Link } from 'react-router-dom';
export function Hero() {
  const reducedMotion = useReducedMotion();
  return (
    <section>
      <motion.p initial={reducedMotion ? false : { opacity: 0 }} animate={{ opacity: 1 }}>
        Your tasks, notes, and next good idea—<span>together in a space.</span>
      </motion.p>
      <motion.div className="skald-button" whileHover={{ y: -2 }}>
        <Link to="/signup">Get started</Link>
      </motion.div>
    </section>
  );
}
"""
    sanitized = sanitize_motion_output(raw_patched)
    assert '<motion.span className="inline-flex"' in sanitized
    assert '<Link className="skald-button"' in sanitized
    res = verify_patch(orig, sanitized, runtime="framer-motion")
    assert res.passed, res.errors

def test_verify_patch_blocks_unused_reduced_motion_var() -> None:
    orig = "export function Card() { return <div>Hello</div>; }"
    unused = """
import { motion, useReducedMotion } from 'framer-motion';
export function Card() {
  const reducedMotion = useReducedMotion();
  return <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}>Hello</motion.div>;
}
"""
    res = verify_patch(orig, unused, runtime="framer-motion")
    assert not res.passed
    assert any("never applied" in e for e in res.errors)

def test_sanitize_converts_logical_and_motion_prop_to_ternary() -> None:
    dirty = """
import { motion, useReducedMotion } from 'motion/react';
export function Card() {
  const reducedMotion = useReducedMotion();
  return <motion.article whileHover={!reducedMotion && { y: -4, scale: 1.02 }}>Hi</motion.article>;
}
"""
    cleaned = sanitize_motion_output(dirty)
    assert "whileHover={!reducedMotion ? { y: -4, scale: 1.02 } : undefined}" in cleaned
