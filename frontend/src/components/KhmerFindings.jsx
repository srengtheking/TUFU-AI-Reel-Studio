import { useI18n } from "../i18n.jsx";

const CLS = { pass: "done", fail: "failed", unchecked: "queued" };

/** What the Khmer quality director found in one text. A pass means "no fault found"; only a reader can call it good Khmer. */
export default function KhmerFindings({ quality, onFix }) {
  const { t } = useI18n();
  if (!quality?.status) return null;
  return (
    <div className="kh-findings">
      <p className="small">
        <span className={`chip ${CLS[quality.status]}`}>{t(`kq_${quality.status}`)}</span> {quality.corrected > 0 && `${t("kq_corrected")}: ${quality.corrected}. `}
        <span className="muted">{quality.status === "pass" ? t("kq_pass_note") : quality.note}</span>
      </p>
      {quality.issues.length > 0 && (
        <ul className="notes">
          {quality.issues.map((i, n) => (
            <li key={n} className="small">
              <span className={`chip ${i.severity === "error" ? "failed" : ""}`}>{t(`kq_k_${i.kind}`, i.kind)}</span>{" "}
              <span className="lq-frag" lang="km">{i.quote}</span>{i.better && <> → <span className="lq-frag" lang="km">{i.better}</span></>} · {i.why}
              {onFix && i.better && <> <button type="button" className="ghost small" onClick={() => onFix(i)}>{t("lq_apply")}</button></>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
