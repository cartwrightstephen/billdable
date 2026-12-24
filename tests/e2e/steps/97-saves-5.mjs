// Slow, refused and lost saves over every form, part 5 (tests/e2e/saves.mjs). Run by tests/e2e/smoke.mjs.
import { savesSteps } from "../saves.mjs";

export default (ctx) => savesSteps(ctx, "changeorder pullback revise nowaiver".split(" "));
