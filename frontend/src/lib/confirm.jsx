import { useEffect, useRef, useState } from "react";
import { Field, Modal } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";

let show = null;

/**
 * Ask before something that cannot be undone. Resolves true/false, or the typed text (null = cancelled) with ``input``.
 *   if (!(await ask(t("confirm_delete"), { danger: true }))) return;
 */
export function ask(message, options = {}) {
  return new Promise((resolve) => {
    if (!show) resolve(options.input ? null : false);
    else show({ message, ...options, resolve });
  });
}

export function ConfirmHost() {
  const { t } = useI18n();
  const [q, setQ] = useState(null);
  const [text, setText] = useState("");
  const ok = useRef(null);
  useEffect(() => {
    show = (x) => {
      setText(x.input?.value ?? "");
      setQ(x);
    };
    return () => {
      show = null;
    };
  }, []);
  useEffect(() => {
    if (q && !q.input) ok.current?.focus();
  }, [q]);
  if (!q) return null;
  const close = (yes) => {
    setQ(null);
    q.resolve(q.input ? (yes ? text : null) : yes);
  };
  const missing = q.input?.required && !text.trim();
  return (
    <Modal title={q.title || t("confirm")} onClose={() => close(false)}>
      <form
        className="stack gap"
        onSubmit={(e) => {
          e.preventDefault();
          if (!missing) close(true);
        }}
      >
        <p className="confirm-text">{q.message}</p>
        {q.input && (
          <Field label={q.input.label || t("reason")}>
            <input
              autoFocus
              value={text}
              maxLength={300}
              placeholder={q.input.placeholder}
              onChange={(e) => setText(e.target.value)}
            />
          </Field>
        )}
        <div className="row end">
          <button type="button" className="ghost" onClick={() => close(false)}>
            {t("cancel")}
          </button>
          <button
            ref={ok}
            type="submit"
            className={q.danger ? "danger-fill" : ""}
            disabled={missing}
          >
            {q.action || t("confirm")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
