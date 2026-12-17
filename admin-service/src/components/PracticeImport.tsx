import { useState } from "react";
import { Link } from "react-router-dom";
import { checkPractice, parsePractice, savePractice, type PracticeCourse,
  type PracticeRow, type Report } from "../lib/practiceApi";

const fields = [
  ["unit", "Chương"], ["lesson", "Bài học"], ["reading", "Đoạn đọc"],
  ["question", "Câu hỏi"], ["answer", "Đáp án gốc"], ["explanation", "Giải thích"],
] as const;
const metadata = [
  ["title", "Tên khóa học"], ["source", "Nguồn tài liệu"], ["credit", "Tác giả"],
  ["license", "Giấy phép hoặc căn cứ sử dụng"],
] as const;

export function PracticeImport({ active, busy, setBusy, onImported, onClose }: {
  active: boolean;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onImported: () => void;
  onClose: () => void;
}) {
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
    catch (e) { setError(e instanceof Error ? e.message : "Không thể xử lý tệp."); }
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
  if (created) return <p role="status">Đã tạo bản nháp.{" "}
    <Link to={`/admin/courses/${created}/units`} onClick={onClose}>Mở danh sách chương</Link>
  </p>;

  return <section style={{ overflowY: "auto" }}>
    <fieldset disabled={busy} className="stack form" style={{ border: 0, minWidth: 0 }}>
      {!reviewing && <>
        <p>Chọn CSV, TSV, JSON theo mẫu hoặc Grammar Gym, MDX (Completa), QTI 1.2 XML
          hoặc IMS CC dạng văn bản. Tối đa 5 MB và 500 câu.{" "}
          <a href="/course-practice.csv" download>Tải mẫu CSV</a></p>
        <details>
          <summary>Nguồn và định dạng được hỗ trợ</summary>
          <ul>
            <li><a href="https://github.com/lukitun/grammar-gym/tree/master/build/topics" target="_blank" rel="noreferrer">Grammar Gym</a> · JSON từng chủ đề. Chỉ dùng khi có quyền sao chép.</li>
            <li><a href="https://github.com/sazardev/english-from-zero-to-fluent/tree/714b2212b9ab1d95eb220eca0033d681ca7c9212/book" target="_blank" rel="noreferrer">English from Zero to Fluent</a> · bảng Completa trong MDX phần 9.</li>
            <li><a href="https://www.open.edu/openlearn/languages/everyday-english-1/content-section-overview" target="_blank" rel="noreferrer">OpenLearn</a> · kiểm tra hạn chế phi thương mại và quyền bên thứ ba. Chỉ nhận gói IMS CC văn bản đơn giản hoặc QTI 1.2 một đáp án.</li>
          </ul>
        </details>
        <input aria-label="Tệp bài tập" type="file" accept=".json,.csv,.tsv,.mdx,.imscc,.zip,.xml"
          onChange={event => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (!file) return;
            change({rows: []});
            void run(async () => {
              if (file.size > 5 * 1024 * 1024) throw new Error("Tệp vượt quá 5 MB.");
              const parsed = await parsePractice(file);
              change({ rows: parsed, title: file.name.replace(/\.[^.]+$/, ""), source: file.name,
                credit: "", license: "" });
              setIndex(0);
            });
          }} />
        {row && <>
          {metadata.map(([key, label]) => <label key={key}>{label}
            <input className="input" value={course[key]} onChange={e => change({ [key]: e.target.value })} />
          </label>)}
          <label>Trình độ
            <select className="input" value={course.level} onChange={e => change({level: e.target.value})}>
              {["A1","A2","B1","B2","C1","C2"].map(l => <option key={l}>{l}</option>)}
            </select>
          </label>
          <p>Dùng {"{blank}"} để đánh dấu chỗ trống. Đoạn đọc cần có câu hỏi và đáp án đi kèm.</p>
          {report && <section role="alert">
            <strong>{report.errors.length} câu cần sửa trước khi nhập</strong>
            {report.errors.map(e => <p key={e.row}><button className="ghost-button"
              onClick={() => setIndex(e.row-1)}>Câu {e.row}</button> {e.message}</p>)}
          </section>}
        </>}
      </>}
      {row && <>
        {reviewing && <p><strong>{course.title} · {course.level}</strong> · {rows.length} câu,
          {" "}{report.warnings.length} cảnh báo. Hãy trả lời từng câu khi khóa đáp án đang ẩn.</p>}
        {reviewing && <details>
          <summary>Đối chiếu hàng loạt bằng bộ đáp án độc lập</summary>
          <label>Dán mỗi đáp án một dòng, theo đúng thứ tự câu hỏi
            <textarea className="input" rows={5} value={keyText} onChange={e => setKeyText(e.target.value)} />
          </label>
          <button className="ghost-button" onClick={() => {
            const keys = keyText.trim().split(/\r?\n/).map(line => line.trim());
            if (keys.length !== rows.length || keys.some(k => !k)) {
              setError(`Cần đúng ${rows.length} dòng, không để trống đáp án.`);
              return;
            }
            setError("");
            setAnswers(keys);
            const mismatch = rows.findIndex((r,i) => keys[i] !== r.answer.trim());
            setIndex(mismatch < 0 ? 0 : mismatch);
          }}>Đối chiếu cả tệp</button>
        </details>}
        <label>Chọn câu
          <select className="input" value={index} onChange={e => setIndex(Number(e.target.value))}>
            {rows.map((r,i) => <option key={i} value={i}>{i+1}. {r.lesson} · {r.question.slice(0,50)}</option>)}
          </select>
        </label>
        {!reviewing ? <>
          {fields.map(([key, label]) => <label key={key}>{label}
            <textarea className="input" rows={key === "reading" && row.reading ? 6 : 2}
              value={row[key]} onChange={e => edit({ [key]: e.target.value })} />
          </label>)}
          <label>Lựa chọn, mỗi dòng một phương án. Để trống nếu điền từ.
            <textarea className="input" rows={4} value={row.options.join("\n")}
              onChange={e => edit({ options: e.target.value ? e.target.value.split("\n") : [] })} />
          </label>
          <button className="ghost-button" disabled={rows.length >= 500} onClick={() => {
            change({ rows: [...rows, {...row, question: "", options: [], answer: "", explanation: ""}] });
            setIndex(rows.length);
          }}>Thêm câu cho bài này</button>
          <button className="primary-button" disabled={metadata.some(([k]) => !course[k].trim())}
            onClick={() => void run(async () => {
              const result = await checkPractice(course);
              setReport(result);
              setIndex(result.errors.length ? result.errors[0].row-1 : Math.max(0,rows.findIndex((_,i) => !answers[i])));
            })}>Kiểm tra {rows.length} câu</button>
        </> : <>
          {row.reading && <article style={{whiteSpace:"pre-wrap"}}>{row.reading}</article>}
          <strong>{row.question.replace("{blank}","____")}</strong>
          <label>Đáp án đối chiếu
            {row.options.length ? <select className="input" value={answers[index] ?? ""}
              onChange={e => answer(e.target.value)}>
              <option value="">Chọn đáp án</option>
              {row.options.map(o => <option key={o} value={o}>{o}</option>)}
            </select> : <input className="input" value={answers[index] ?? ""}
              onChange={e => answer(e.target.value)} />}
          </label>
          {answers[index] && answers[index].trim() !== row.answer.trim() &&
            <p role="alert">Không khớp đáp án gốc. Kiểm tra lại câu hỏi và đáp án trước khi nhập.</p>}
          {answers[index]?.trim() === row.answer.trim() && <p>Khớp đáp án. {row.explanation}</p>}
          {issue && <label className="checkbox"><input type="checkbox" checked={accepted.includes(index+1)}
            onChange={e => setAccepted(e.target.checked ? [...accepted,index+1] : accepted.filter(n => n !== index+1))} />
            Đã kiểm tra và xác nhận cách viết. {issue.message}</label>}
          <button className="ghost-button" onClick={() => change({})}>Sửa dữ liệu và kiểm tra lại</button>
          {pending >= 0 ? <button className="primary-button" onClick={() => setIndex(pending)}>
            Đến câu cần đối chiếu ({pending+1})</button> : <>
            <label className="checkbox"><input type="checkbox" checked={rights} onChange={e => setRights(e.target.checked)} />
              Tôi đã rà soát nội dung và có quyền sử dụng, kể cả tài liệu bên thứ ba.</label>
            <button className="primary-button" disabled={!rights} onClick={() => void run(async () => {
              const saved = await savePractice(course, report.digest, answers, accepted, rights);
              setCreated(saved.id);
              onImported();
            })}>Nhập bản nháp đã kiểm tra</button>
          </>}
        </>}
      </>}
      {busy && <p role="status">Đang xử lý…</p>}
      {error && <p role="alert">{error}</p>}
    </fieldset>
  </section>;
}
