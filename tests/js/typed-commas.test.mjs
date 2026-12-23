// A number box in a schedule's table with "30,5" in it says so under itself, and nothing is sent.
// node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

installFakeDom();
const { refuseCommas } = await import("../../static/js/forms.js");

test("a box with a comma out of place is refused under itself, and cleared once it is right", () => {
  const spans = {};
  const box = (id, value, disabled = false) => ({ id, value, disabled, dataset: {}, attrs: {}, focused: 0, closest: () => null, focus() { this.focused += 1; },
    after(el) { spans[el.id] = el; }, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; } });
  const boxes = [box("a", "1,200"), box("b", "30,5"), box("c", "7,5", true), box("d", "")];
  document.querySelectorAll = () => boxes;
  document.getElementById = (id) => spans[id] || null;
  document.createElement = () => ({ setAttribute() {} });
  assert.equal(refuseCommas("x"), true);
  assert.deepEqual([Object.keys(spans), spans["b-err"].textContent, boxes[1].attrs["aria-invalid"], boxes[1].focused],
    [["b-err"], "Use a comma only between thousands, like 1,200 or 12,000.5.", "true", 1]);
  boxes[1].value = "30.5";
  assert.equal(refuseCommas("x"), false);
  assert.deepEqual([spans["b-err"].textContent, boxes[1].attrs["aria-invalid"]], ["", undefined]);
});
