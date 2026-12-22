import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useI18n } from "../lib/i18n";
import { importOpenCourse, listOpenCourses, type OpenCourse } from "../lib/adminApi";

const queryKey = ["open-course-catalog"];

export function OpenCoursePicker({ busy, setBusy, onImported, onClose }: {
  busy: boolean;
  setBusy: (value: boolean) => void;
  onImported: () => void;
  onClose: () => void;
}) {
  const c = useI18n().t.openCourses;
  const client = useQueryClient();
  const { data, error, refetch } = useQuery({ queryKey, queryFn: listOpenCourses, retry: false, staleTime: 0 });
  const [key, setKey] = useState("");
  const [failure, setFailure] = useState("");
  const [created, setCreated] = useState("");
  const item = data?.find(course => course.key === key) ?? data?.[0];

  if (error && !data) return <section role="alert">
    <p>{error.message}</p>
    <button className="ghost-button" onClick={() => void refetch()}>{c.retry}</button>
  </section>;
  if (!item) return <p role="status">{data ? c.empty : c.loading}</p>;

  const lessons = item.units.flatMap(unit => unit.lessons);
  const count = lessons.reduce((sum, lesson) => sum + lesson.exercises.length, 0);

  async function importDraft(course: OpenCourse) {
    setFailure("");
    setBusy(true);
    try {
      const id = await importOpenCourse(course.key);
      setCreated(id);
      client.setQueryData<OpenCourse[]>(queryKey, current =>
        current?.map(row => row.key === course.key ? { ...row, imported_id: id } : row));
      onImported();
    } catch (err) {
      setFailure(err instanceof Error ? err.message : c.importFailed);
      void refetch();
    } finally {
      setBusy(false);
    }
  }

  return <section style={{ overflowY: "auto" }}>
    <label>{c.pickCourse}
      <select className="input" value={item.key} disabled={busy}
        onChange={event => { setKey(event.target.value); setFailure(""); }}>
        {data?.map(course => <option key={course.key} value={course.key}>
          {course.level} · {course.title}{course.imported_id ? ` · ${c.imported}` : ""}
        </option>)}
      </select>
    </label>
    <p><strong>{c.counts.replace("{units}", String(item.units.length)).replace("{lessons}", String(lessons.length)).replace("{questions}", String(count))}</strong></p>
    <p>{c.source} <a href={item.source} target="_blank" rel="noreferrer">{item.credit}</a></p>
    <details key={item.key + "-license"}>
      <summary>{c.license}</summary>
      <pre style={{ whiteSpace: "pre-wrap" }}>{item.license}</pre>
    </details>
    <p>{c.cefrNote}</p>
    {failure && <p role="alert">{failure}</p>}
    {item.imported_id ? <p role="status">
      {created === item.imported_id ? c.draftCreated : c.alreadyImported}{" "}
      <Link to={`/admin/courses/${item.imported_id}/units`} onClick={onClose}>{c.openUnits}</Link>
    </p> : <button className="primary-button" disabled={busy} onClick={() => void importDraft(item)}>
      {busy ? c.importing : c.importDraft}
    </button>}
    <section key={item.key}>
      {item.units.map(unit => <section key={unit.title}>
        <h4>{unit.title}</h4>
        {unit.lessons.map(lesson => <details key={lesson.title}>
          <summary>{lesson.title} ({c.questionCount.replace("{n}", String(lesson.exercises.length))})</summary>
          <ol>{lesson.exercises.map(ex => <li key={ex.question}>
            {ex.question.replace("{blank}", "_____")}
            {ex.options && <p>{ex.options.map(option => option.text).join(" / ")}</p>}
            <p>{c.answer} <strong>{ex.correct_answer}</strong> {ex.explanation}</p>
          </li>)}</ol>
        </details>)}
      </section>)}
    </section>
  </section>;
}
