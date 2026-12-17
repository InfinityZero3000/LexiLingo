select coalesce(jsonb_object_agg(l.id::text || ':' || (ex->>'id'), ex->>'correct_answer'), '{}')
from lessons l, jsonb_array_elements(l.content::jsonb->'exercises') ex
where ex->>'id' is not null and ex->>'correct_answer' is not null;
