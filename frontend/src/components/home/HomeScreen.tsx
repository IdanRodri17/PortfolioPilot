"use client";

/**
 * V55: the home screen (/finance without a tab), in its own look: the
 * household's money as a tank of ice and water, what is waiting beside it, then
 * the goal, the split by kind and what is worth checking. It loads its own data
 * once the household is here; every card shows its own wait and its own error.
 * The other tabs keep the shared shell (AppNav and the tokens in globals.css).
 */

import { useCallback, useRef, useState } from "react";
import { getGoals, getNetWorth } from "@/lib/financeApi";
import type { Household } from "@/lib/financeApi";
import { getForgottenScan } from "@/lib/forgottenApi";
import { getInsuranceCheck } from "@/lib/insuranceCheckApi";
import { Ahead } from "./Ahead";
import { Checks } from "./Checks";
import { InsuranceFold, YearlyFold } from "./Folds";
import { cx } from "./format";
import { GoalCard } from "./GoalCard";
import { Header } from "./Header";
import { HomeNav } from "./HomeNav";
import { Kinds } from "./Kinds";
import { Tank } from "./Tank";
import { Toast } from "./Toast";
import type { Say, ToastData } from "./Toast";
import { useLoad } from "./useLoad";
import { useNudges } from "./useNudges";
import { voiceFont } from "./voiceFont";
import s from "./home.module.css";

export function HomeScreen({
  h,
  failed,
  retry,
  memberName,
}: {
  h: Household | null;
  failed: boolean;
  retry: () => void;
  memberName: Map<number, string>;
}) {
  const [toast, setToast] = useState<ToastData | null>(null);
  const say = useCallback<Say>((text, undo) => setToast({ id: Date.now(), text, undo }), []);
  const closeToast = useCallback(() => setToast(null), []);

  const money = useLoad(getNetWorth, h);
  const nudges = useNudges(h, say);
  const goals = useLoad(getGoals, h);
  const scan = useLoad(getForgottenScan, h);
  const insurance = useLoad(getInsuranceCheck, h);

  const insuranceFold = useRef<HTMLDetailsElement>(null);
  function showInsurance() {
    const fold = insuranceFold.current;
    if (!fold) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    fold.open = true;
    fold.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
    fold.querySelector("summary")?.focus({ preventScroll: true });
  }

  return (
    <>
      {/* pp-home: globals.css colours the page behind it */}
      <div className={cx("pp-home", s.home, voiceFont.variable)} dir="rtl">
        <div className={s.app}>
          <HomeNav />
          <main className={s.main}>
            {failed ? (
              <section className={cx(s.card, s.loadError)}>
                <h1>לא הצלחתי לטעון את הנתונים.</h1>
                <p>ייתכן שהחיבור נפל לרגע.</p>
                <button type="button" className={s.btn} onClick={retry}>
                  לנסות שוב
                </button>
              </section>
            ) : (
              <>
                <Header names={h && h.members.map((m) => m.display_name)} nudges={nudges} say={say} />
                <Tank load={money} h={h} memberName={memberName} />
                <Ahead state={nudges} memberName={memberName} />
                <GoalCard
                  load={goals}
                  money={money.data}
                  today={h?.today ?? null}
                  say={say}
                  onSaved={() => {
                    goals.reload();
                    nudges.reload(); // a goal with a deposit day adds a reminder
                  }}
                />
                <Kinds load={money} />
                <Checks h={h} memberName={memberName} scan={scan} insurance={insurance} onInsurance={showInsurance} />
                <YearlyFold
                  load={scan}
                  onSaved={(msg) => {
                    say(msg);
                    scan.reload();
                    nudges.reload(); // the yearly reminder goes away
                  }}
                />
                <InsuranceFold load={insurance} ref={insuranceFold} />
              </>
            )}
          </main>
        </div>
      </div>
      <Toast toast={toast} onClose={closeToast} />
    </>
  );
}
