// Slow, refused and lost saves over every form, part 7 (tests/e2e/saves.mjs). Run by tests/e2e/smoke.mjs.
import { savesSteps } from "../saves.mjs";

export default (ctx) => savesSteps(ctx, "lienwaiver affidavit affidavitundo lienrow bond dbecheck dbeundo".split(" "));
