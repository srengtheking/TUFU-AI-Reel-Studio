import { useEffect, useRef, useState } from "react";
import { LuShieldCheck } from "react-icons/lu";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { KINDS, setPermission, usePermissions } from "../lib/permissions.js";
import { Badge, Button } from "./kit.jsx";
import { ErrorBox, Toggle, useToast } from "./ui.jsx";

const TONE = { granted: "ok", changed: "warn", revoked: "", missing: "" };
const day = (seconds) => new Date(seconds * 1000).toLocaleDateString();

/** The three switches of one film. ``items`` comes from the server; a switch shows what is saved there. */
export function PermissionSwitches({ project, items }) {
  const { t } = useI18n();
  const toast = useToast();
  const busy = useRef(new Set()); // per switch: a second tick during saving must not get lost
  const [error, fail] = useState(null);
  async function change(kind, on) {
    if (busy.current.has(kind) || (!on && !(await ask(t("perm_revoke_sure"), { danger: true })))) return;
    busy.current.add(kind);
    fail(null);
    try {
      const out = await setPermission(project, kind, on);
      toast(out.held ? t("perm_held", { n: out.held }) : t(on ? "perm_saved" : "perm_revoked"));
    } catch (e) {
      fail(e);
    } finally {
      busy.current.delete(kind);
    }
  }
  return (
    <div className="stack">
      {KINDS.map((kind) => {
        const x = items[kind];
        return (
          <div key={kind}>
            <Toggle checked={x.state === "granted"} onChange={(on) => change(kind, on)} label={t(`perm_${kind}`)} />
            {x.state !== "missing" && (
              <p className={x.state === "changed" ? "warn small" : "muted small"}>
                {t(`perm_s_${x.state}`, { at: day(x.state === "revoked" ? x.revoked : x.granted) })}
              </p>
            )}
          </div>
        );
      })}
      <ErrorBox error={error} />
    </div>
  );
}

/** Asked once for a film. When it is answered only one line stays, with a button to look at it or take it back. */
export default function ProjectPermissions({ project }) {
  const { t } = useI18n();
  const { items, media } = usePermissions(project);
  const [open, show] = useState(false);
  // Stays open after the first answer, so the other two can be answered as well.
  useEffect(() => {
    if (items && !media) show(true);
  }, [!!items, media]);
  if (!items) return null;
  return (
    <section id="step-permission" className="stack" aria-label={t("perm_title")}>
      <div className="row gap wrap">
        <LuShieldCheck aria-hidden="true" />
        <strong>{t("perm_title")}</strong>
        {KINDS.map((k) => (
          <Badge key={k} tone={TONE[items[k].state]}>{`${t(`perm_n_${k}`)}: ${t(items[k].state === "granted" ? "perm_yes" : "perm_no")}`}</Badge>
        ))}
        {media && (
          <Button small variant="ghost" aria-expanded={open} onClick={() => show(!open)}>
            {t(open ? "perm_done" : "perm_change")}
          </Button>
        )}
      </div>
      {(!media || open) && (
        <>
          <p className="muted small">{t("perm_help")}</p>
          <PermissionSwitches project={project} items={items} />
        </>
      )}
    </section>
  );
}
