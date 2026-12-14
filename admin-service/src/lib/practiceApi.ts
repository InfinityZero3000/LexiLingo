import { apiFetch } from "./api";
import { ENV } from "./env";

export type PracticeRow = {
  unit: string;
  lesson: string;
  question: string;
  options: string[];
  answer: string;
  explanation: string;
  reading: string;
};

export type PracticeCourse = {
  title: string;
  level: string;
  source: string;
  credit: string;
  license: string;
  rows: PracticeRow[];
};

type Issue = { row: number; message: string };
export type Report = { errors: Issue[]; warnings: Issue[]; digest: string };

async function post<T>(path: string, body: object): Promise<T> {
  const res = await apiFetch<{ data: T }>(`${ENV.backendUrl}/admin/courses/practice/${path}`, {
    method: "POST", body: body instanceof FormData ? body : JSON.stringify(body),
  });
  return res.data;
}

export function parsePractice(file: File) {
  const body = new FormData();
  body.append("file", file);
  return post<PracticeRow[]>("parse", body);
}

export const checkPractice = (course: PracticeCourse) => post<Report>("check", course);

export const savePractice = (course: PracticeCourse, digest: string, answers: string[],
  acknowledged: number[], rights: boolean) =>
  post<{ id: string }>("import", { course, digest, answers, acknowledged, rights });
