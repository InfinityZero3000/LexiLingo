import { useState } from "react";
import { Link } from "react-router-dom";
import { useI18n } from "../lib/i18n";
import { checkPractice, parsePractice, savePractice, type PracticeCourse,
  type PracticeRow, type Report } from "../lib/practiceApi";

const fields = [
  ["unit", "fieldUnit"], ["lesson", "fieldLesson"], ["reading", "fieldReading"],
  ["question", "fieldQuestion"], ["answer", "fieldAnswer"], ["explanation", "fieldExplanation"],
] as const;
const metadata = [
  ["title", "metaTitle"], ["source", "metaSource"], ["credit", "metaCredit"],
  ["license", "metaLicense"],
] as const;

export function PracticeImport({ active, busy, setBusy, onImported, onClose }: {
  active: boolean;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onImported: () => void;
  onClose: () => void;
}) {
  const c = useI18n().t.practiceImport;
  const [course, setCourse] = useState<PracticeCourse>({
    title: "", level: "A1", source: "", credit: "", license: "", rows: [],
  });
  const [index, setIndex] = useState(0);
  const [error, setError] = useState("");
  const [report, setReport] = useState<Report>();
  const [answers, setAnswers] = useState<string[]>([]);
  const [accepted, setAccepted] = useState<number[]>([]);
  const [keyText, setKeyText] = useState("");
  const [rights, setRights] = useState(false);
  const [created, setCreated] = useState("");
  const { rows } = course;
  const row = rows[index];
  const reviewing = report && !report.errors.length;
  const issue = report?.warnings.find(w => w.row === index + 1);
  const pending = rows.findIndex((r, i) => !answers[i]?.trim() || answers[i].trim() !== r.answer.trim()
    || (report?.warnings.some(w => w.row === i + 1) && !accepted.includes(i + 1)));

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (e) { setError(e instanceof Error ? e.message : c.processFailed); }
    finally { setBusy(false); }
  }

  function change(update: Partial<PracticeCourse>) {
    setCourse({ ...course, ...update });
    setError("");
    setReport(undefined);
    setRights(false);
    setKeyText("");
    if (update.rows) {
      setAccepted(accepted.filter(n => rows[n-1] === update.rows?.[n-1]));
      setAnswers(update.rows.map((r,i) => r === rows[i] ? answers[i] ?? "" : ""));
    }
  }
  function answer(value: string) {
    setAnswers(rows.map((_,i) => i === index ? value : answers[i] ?? ""));
  }
  function edit(update: Partial<PracticeRow>) {
    change({ rows: rows.map((r,i) => i === index ? { ...r, ...update } : r) });
  }

  if (!active) return null;
  if (created) return <p role="status">{c.draftCreated}{" "}
    <Link to={`/admin/courses/${created}/units`} onClick={onClose}>{c.openUnits}</Link>
  </p>;

  return <section style={{ overflowY: "auto" }}>
    <fieldset disabled={busy} className="stack form" style={{ border: 0, minWidth: 0 }}>
      {!reviewing && <>
        <p>{c.intro}{" "}
          <a href="/course-practice.csv" download>{c.downloadSample}</a></p>
        <details>
          <summary>{c.sourcesTitle}</summary>
          <ul>
            <li><a href="https://github.com/lukitun/grammar-gym/tree/master/build/topics" target="_blank" rel="noreferrer">Grammar Gym</a> · {c.sourceGrammarGym}</li>
            <li><a href="https://github.com/sazardev/english-from-zero-to-fluent/tree/714b2212b9ab1d95eb220eca0033d681ca7c9212/book" target="_blank" rel="noreferrer">English from Zero to Fluent</a> · {c.sourceZeroToFluent}</li>
            <li><a href="https://www.open.edu/openlearn/languages/everyday-english-1/content-section-overview" target="_blank" rel="noreferrer">OpenLearn</a> · {c.sourceOpenLearn}</li>
          </ul>
        </details>
        <input aria-label={c.fileLabel} type="file" accept=".json,.csv,.tsv,.mdx,.imscc,.zip,.xml"
          onChange={event => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (!file) return;
            change({rows: []});
            void run(async () => {
              if (file.size > 5 * 1024 * 1024) throw new Error(c.fileTooLarge);
              const parsed = await parsePractice(file);
              change({ rows: parsed, title: file.name.replace(/\.[^.]+$/, ""), source: file.name,
                credit: "", license: "" });
              setIndex(0);
            });
          }} />
        {row && <>
          {metadata.map(([key, label]) => <label key={key}>{c[label]}
            <input className="input" value={course[key]} onChange={e => change({ [key]: e.target.value })} />
          </label>)}
          <label>{c.level}
            <select className="input" value={course.level} onChange={e => change({level: e.target.value})}>
              {["A1","A2","B1","B2","C1","C2"].map(l => <option key={l}>{l}</option>)}
            </select>
          </label>
          <p>{c.blankHint}</p>
          {report && <section role="alert">
            <strong>{c.errorsToFix.replace("{n}", String(report.errors.length))}</strong>
            {report.errors.map(e => <p key={e.row}><button className="ghost-button"
              onClick={() => setIndex(e.row-1)}>{c.rowN.replace("{n}", String(e.row))}</button> {e.message}</p>)}
          </section>}
        </>}
      </>}
      {row && <>
        {reviewing && <p><strong>{course.title} · {course.level}</strong> · {c.reviewSummary
          .replace("{n}", String(rows.length)).replace("{warnings}", String(report.warnings.length))}</p>}
        {reviewing && <details>
          <summary>{c.bulkTitle}</summary>
          <label>{c.bulkLabel}
            <textarea className="input" rows={5} value={keyText} onChange={e => setKeyText(e.target.value)} />
          </label>
          <button className="ghost-button" onClick={() => {
            const keys = keyText.trim().split(/\r?\n/).map(line => line.trim());
            if (keys.length !== rows.length || keys.some(k => !k)) {
              setError(c.bulkCountError.replace("{n}", String(rows.length)));
              return;
            }
            setError("");
            setAnswers(keys);
            const mismatch = rows.findIndex((r,i) => keys[i] !== r.answer.trim());
            setIndex(mismatch < 0 ? 0 : mismatch);
          }}>{c.bulkCheck}</button>
        </details>}
        <label>{c.pickRow}
          <select className="input" value={index} onChange={e => setIndex(Number(e.target.value))}>
            {rows.map((r,i) => <option key={i} value={i}>{i+1}. {r.lesson} · {r.question.slice(0,50)}</option>)}
          </select>
        </label>
        {!reviewing ? <>
          {fields.map(([key, label]) => <label key={key}>{c[label]}
            <textarea className="input" rows={key === "reading" && row.reading ? 6 : 2}
              value={row[key]} onChange={e => edit({ [key]: e.target.value })} />
          </label>)}
          <label>{c.optionsLabel}
            <textarea className="input" rows={4} value={row.options.join("\n")}
              onChange={e => edit({ options: e.target.value ? e.target.value.split("\n") : [] })} />
          </label>
          <button className="ghost-button" disabled={rows.length >= 500} onClick={() => {
            change({ rows: [...rows, {...row, question: "", options: [], answer: "", explanation: ""}] });
            setIndex(rows.length);
          }}>{c.addRow}</button>
          <button className="primary-button" disabled={metadata.some(([k]) => !course[k].trim())}
            onClick={() => void run(async () => {
              const result = await checkPractice(course);
              setReport(result);
              setIndex(result.errors.length ? result.errors[0].row-1 : Math.max(0,rows.findIndex((_,i) => !answers[i])));
            })}>{c.checkN.replace("{n}", String(rows.length))}</button>
        </> : <>
          {row.reading && <article style={{whiteSpace:"pre-wrap"}}>{row.reading}</article>}
          <strong>{row.question.replace("{blank}","____")}</strong>
          <label>{c.keyAnswer}
            {row.options.length ? <select className="input" value={answers[index] ?? ""}
              onChange={e => answer(e.target.value)}>
              <option value="">{c.chooseAnswer}</option>
              {row.options.map(o => <option key={o} value={o}>{o}</option>)}
            </select> : <input className="input" value={answers[index] ?? ""}
              onChange={e => answer(e.target.value)} />}
          </label>
          {answers[index] && answers[index].trim() !== row.answer.trim() &&
            <p role="alert">{c.mismatch}</p>}
          {answers[index]?.trim() === row.answer.trim() && <p>{c.match} {row.explanation}</p>}
          {issue && <label className="checkbox"><input type="checkbox" checked={accepted.includes(index+1)}
            onChange={e => setAccepted(e.target.checked ? [...accepted,index+1] : accepted.filter(n => n !== index+1))} />
            {c.acceptSpelling} {issue.message}</label>}
          <button className="ghost-button" onClick={() => change({})}>{c.editAgain}</button>
          {pending >= 0 ? <button className="primary-button" onClick={() => setIndex(pending)}>
            {c.goToPending.replace("{n}", String(pending+1))}</button> : <>
            <label className="checkbox"><input type="checkbox" checked={rights} onChange={e => setRights(e.target.checked)} />
              {c.rightsConfirm}</label>
            <button className="primary-button" disabled={!rights} onClick={() => void run(async () => {
              const saved = await savePractice(course, report.digest, answers, accepted, rights);
              setCreated(saved.id);
              onImported();
            })}>{c.importChecked}</button>
          </>}
        </>}
      </>}
      {busy && <p role="status">{c.processing}</p>}
      {error && <p role="alert">{error}</p>}
    </fieldset>
  </section>;
}
