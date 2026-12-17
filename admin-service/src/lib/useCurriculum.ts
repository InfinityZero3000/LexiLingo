import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type AdminResponse, listCoursesAdmin, listLessonsAdmin, listUnitsAdmin } from "./adminApi";

// Keep filters, rows, errors and loading state together. A mutation finishing
// after a filter change refreshes the currently visible list as well.
function useCurriculumList<T>(
  resource: "courses" | "units" | "lessons",
  params: object,
  queryFn: () => Promise<AdminResponse<T>>,
) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["curriculum", resource, params],
    queryFn,
    staleTime: 0,
    gcTime: 0,
  });
  const reload = async () => {
    const filters = { queryKey: ["curriculum", resource] };
    // A still-pending first load can predate a successful mutation.
    await client.cancelQueries(filters);
    await client.invalidateQueries(filters);
  };
  return { data: query.data?.data, loading: query.isFetching, error: query.error, reload };
}

export function useCourses(params: NonNullable<Parameters<typeof listCoursesAdmin>[0]>) {
  return useCurriculumList("courses", params, () => listCoursesAdmin(params));
}

export function useUnits(courseId?: string, search?: string) {
  return useCurriculumList("units", { courseId, search }, () => listUnitsAdmin(courseId, search));
}

export function useLessons(params: Parameters<typeof listLessonsAdmin>[0]) {
  return useCurriculumList("lessons", params, () => listLessonsAdmin(params));
}
