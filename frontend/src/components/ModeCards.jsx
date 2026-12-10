import { FiArrowUpRight, FiEdit3, FiFilm, FiImage, FiZap } from "react-icons/fi";
import { useI18n } from "../i18n/i18n.jsx";

const MODES = [
  ["auto", FiZap],
  ["text", FiEdit3],
  ["image", FiImage],
  ["long", FiFilm],
];

export default function ModeCards() {
  const { t } = useI18n();
  return (
    <div className="mode-cards">
      {MODES.map(([mode, Icon]) => (
        <a key={mode} href={`#/create/${mode}`} className="mode-card">
          <span className="mode-card-top" aria-hidden="true">
            <span className="mode-icon"><Icon /></span>
            <FiArrowUpRight className="mode-arrow" />
          </span>
          <strong>{t(`mode_${mode}`)}</strong>
          <small>{t(`mode_${mode}_d`)}</small>
        </a>
      ))}
    </div>
  );
}
