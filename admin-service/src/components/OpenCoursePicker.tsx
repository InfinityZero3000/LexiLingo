import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { importOpenCourse, listOpenCourses, type OpenCourse } from "../lib/adminApi";

const queryKey = ["open-course-catalog"];

export function OpenCoursePicker({ busy, setBusy, onImported, onClose }: {
  busy: boolean;
  setBusy: (value: boolean) => void;
  onImported: () => void;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const { data, error, refetch } = useQuery({ queryKey, queryFn: listOpenCourses, retry: false, staleTime: 0 });
  const [key, setKey] = useState("");
  const [failure, setFailure] = useState("");
  const [created, setCreated] = useState("");
  const item = data?.find(course => course.key === key) ?? data?.[0];

  if (error && !data) return <section role="alert">
    <p>{error.message}</p>
    <button className="ghost-button" onClick={() => void refetch()}>Thử lại</button>
  </section>;
  if (!item) return <p role="status">{data ? "Kho học liệu trống." : "Đang tải học liệu…"}</p>;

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
      setFailure(err instanceof Error ? err.message : "Không nhập được khóa học.");
      void refetch();
    } finally {
      setBusy(false);
    }
  }

  return <section style={{ overflowY: "auto" }}>
    <label>Chọn khóa học
      <select className="input" value={item.key} disabled={busy}
        onChange={event => { setKey(event.target.value); setFailure(""); }}>
        {data?.map(course => <option key={course.key} value={course.key}>
          {course.level} · {course.title}{course.imported_id ? " · Đã nhập" : ""}
        </option>)}
      </select>
    </label>
    <p><strong>{item.units.length} chương · {lessons.length} bài học · {count} câu hỏi</strong></p>
    <p>Nguồn <a href={item.source} target="_blank" rel="noreferrer">{item.credit}</a></p>
    <details key={item.key + "-license"}>
      <summary>Giấy phép MIT</summary>
      <pre style={{ whiteSpace: "pre-wrap" }}>{item.license}</pre>
    </details>
    <p>Trình độ CEFR là gợi ý. Khóa học sẽ ở dạng nháp để bạn kiểm tra từng bài trước khi xuất bản.</p>
    {failure && <p role="alert">{failure}</p>}
    {item.imported_id ? <p role="status">
      {created === item.imported_id ? "Đã tạo bản nháp." : "Khóa học đã được nhập."}{" "}
      <Link to={`/admin/courses/${item.imported_id}/units`} onClick={onClose}>Mở danh sách chương</Link>
    </p> : <button className="primary-button" disabled={busy} onClick={() => void importDraft(item)}>
      {busy ? "Đang nhập…" : "Nhập dưới dạng nháp"}
    </button>}
    <section key={item.key}>
      {item.units.map(unit => <section key={unit.title}>
        <h4>{unit.title}</h4>
        {unit.lessons.map(lesson => <details key={lesson.title}>
          <summary>{lesson.title} ({lesson.exercises.length} câu)</summary>
          <ol>{lesson.exercises.map(ex => <li key={ex.question}>
            {ex.question.replace("{blank}", "_____")}
            {ex.options && <p>{ex.options.map(option => option.text).join(" / ")}</p>}
            <p>Đáp án <strong>{ex.correct_answer}</strong> {ex.explanation}</p>
          </li>)}</ol>
        </details>)}
      </section>)}
    </section>
  </section>;
}
