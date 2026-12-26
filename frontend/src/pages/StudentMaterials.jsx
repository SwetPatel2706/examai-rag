import React, { useEffect, useMemo, useState } from 'react';
import AppLayout from '@/components/layout/AppLayout';
import TopAppBar from '@/components/layout/TopAppBar';
import { PageHeader } from '@/components/ui/page-header';
import { FilterChipGroup, TeacherFilterCheckbox } from '@/components/ui/filter-chips';
import { ViewToggle } from '@/components/ui/view-toggle';
import { Pagination } from '@/components/ui/pagination';
import { SectionHeader } from '@/components/ui/shared';
import { EmptyState, ErrorState } from '@/components/ui/states';
import { MaterialsSkeleton } from '@/components/ui/skeletons';
import { RecentlyAccessedCard } from '@/components/materials/RecentlyAccessedCard';
import { MaterialsTable } from '@/components/materials/MaterialsTable';
import { useApi } from '@/lib/useApi';
import { preloadStudentMaterialsIdle } from '@/lib/lazyRoutes';
import { runWhenIdle } from '@/lib/idlePrefetch';
import { getStudentMaterials, getStudentSubjects, getStudentStats } from '@/api/analytics';
import { getMaterialDownloadUrl } from '@/api/materials';
import { formatDate } from '@/lib/format';

const PAGE_SIZE = 5;

// Stable fallback so `subjects` keeps a constant identity while loading,
// keeping the memos below from re-computing on every render.
const EMPTY_SUBJECTS = [];

// Fixed-delay debounce: the server search request fires only after the user
// pauses typing for `delay` ms, while the controlled input updates instantly.
function useDebouncedValue(value, delay = 300) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export default function StudentMaterials() {
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebouncedValue(search);
  const [courseFilter, setCourseFilter] = useState('All');
  const [selectedTeachers, setSelectedTeachers] = useState(new Set());
  const [view, setView] = useState('list');
  const [page, setPage] = useState(1);
  const [downloadError, setDownloadError] = useState(null);

  const subjectsApi = useApi(getStudentSubjects, [], { key: ['students', 'me', 'subjects'], staleMs: 60_000 });
  const statsApi = useApi(getStudentStats, [], { key: ['students', 'me', 'stats'], staleMs: 30_000 });
  const materialsApi = useApi(
    () =>
      getStudentMaterials({
        subjectId: courseFilter === 'All' ? undefined : courseFilter,
        search: debouncedSearch.trim() || undefined,
        size: 100,
      }),
    [courseFilter, debouncedSearch],
    {
      key: ['students', 'me', 'materials', courseFilter === 'All' ? 'all' : courseFilter, debouncedSearch.trim()],
      staleMs: 60_000,
      keepPreviousData: true,
    }
  );

  const subjects = subjectsApi.data ?? EMPTY_SUBJECTS;

  // The "All" default was already warmed on the dashboard; while the student
  // reads this page, warm the remaining per-subject filter variants plus the
  // sibling defaults (quizzes, flashcards, chat) during idle time.
  React.useEffect(() => {
    if (!subjectsApi.data?.length) return;
    const list = subjectsApi.data;
    runWhenIdle(() => preloadStudentMaterialsIdle(list));
  }, [subjectsApi.data]);
  const courseFilters = useMemo(
    () => ['All', ...subjects.map((s) => s.subjectId)],
    [subjects]
  );
  const subjectNameById = useMemo(
    () => new Map(subjects.map((s) => [s.subjectId, s.name])),
    [subjects]
  );

  // Teachers of the chosen course, or of every enrolled course for "All".
  const teachers = useMemo(() => {
    const seen = new Map();
    for (const s of subjects) {
      if (courseFilter !== 'All' && s.subjectId !== courseFilter) continue;
      for (const t of s.teachers || []) {
        if (!seen.has(t.id)) seen.set(t.id, { id: t.id, name: t.name });
      }
    }
    return [...seen.values()];
  }, [subjects, courseFilter]);

  const recentMaterials = statsApi.data?.recentMaterials || [];

  // Teacher filter + pagination are applied client-side: the API accepts a
  // single teacher_id, so multi-teacher selection can't be expressed server-side.
  const filteredMaterials = useMemo(() => {
    const all = materialsApi.data?.items || [];
    if (selectedTeachers.size === 0) return all;
    return all.filter((mat) => selectedTeachers.has(mat.teacherId));
  }, [materialsApi.data, selectedTeachers]);

  const totalCount = filteredMaterials.length;
  const totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const paginatedMaterials = filteredMaterials.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  const tableMaterials = paginatedMaterials.map((mat) => ({
    id: mat.id,
    name: mat.name,
    course: subjectNameById.get(mat.subjectId) || 'Unknown',
    dateAdded: formatDate(mat.uploadedAt, { withYear: true }),
    owner: mat.teacherName || 'Unknown',
    ownerId: mat.teacherId,
    type: mat.fileType,
  }));

  function toggleTeacher(teacherId, checked) {
    setSelectedTeachers((prev) => {
      const next = new Set(prev);
      if (checked) next.add(teacherId);
      else next.delete(teacherId);
      return next;
    });
    setPage(1);
  }

  function handleCourseChange(course) {
    setCourseFilter(course);
    // Drop teachers who don't teach the new course: their checkbox is gone,
    // so a leftover selection would filter invisibly.
    if (course !== 'All') {
      const teacherIds = new Set((subjects.find((s) => s.subjectId === course)?.teachers || []).map((t) => t.id));
      setSelectedTeachers((prev) => new Set([...prev].filter((id) => teacherIds.has(id))));
    }
    setPage(1);
  }

  function handleSearchChange(value) {
    setSearch(value);
    setPage(1);
  }

  async function handleDownload(material) {
    setDownloadError(null);
    // Open the target window synchronously so the popup isn't blocked after the await.
    const win = window.open('', '_blank');
    try {
      const { url } = await getMaterialDownloadUrl(material.id);
      if (win) win.location.href = url;
    } catch (err) {
      win?.close();
      setDownloadError(`Could not download: ${err.message}`);
    }
  }

  if (subjectsApi.loading || materialsApi.loading) {
    return (
      <AppLayout role="student">
        <MaterialsSkeleton />
      </AppLayout>
    );
  }

  if (subjectsApi.error) {
    return (
      <AppLayout role="student">
        <ErrorState message={subjectsApi.error.message} onRetry={subjectsApi.reload} />
      </AppLayout>
    );
  }

  return (
    <AppLayout role="student">
      <TopAppBar
        searchPlaceholder="Search resources..."
        searchValue={search}
        onSearchChange={handleSearchChange}
      />

      <div className="-mx-margin-mobile -mb-margin-mobile lg:-m-margin-desktop lg:mt-0 lg:pt-20 px-sp-md lg:px-sp-lg pb-sp-xl">
        {downloadError && <div role="alert" className="mb-sp-md p-sp-md bg-error-container text-error rounded-2xl">{downloadError}</div>}
        <PageHeader
          title="Resources"
          description="Materials approved by your teachers, grouped by course."
        />

        {/* Browse by Course */}
        <section className="mb-sp-md">
          <h3 className="font-label-md text-label-md text-on-surface-variant uppercase tracking-wider mb-sp-sm">
            Browse by Course
          </h3>
          <FilterChipGroup
            options={courseFilters}
            value={courseFilter}
            onChange={handleCourseChange}
            labelById={(id) => (id === 'All' ? 'All' : subjectNameById.get(id) || id)}
          />
        </section>

        {/* Filter by Teacher */}
        {teachers.length > 0 && (
          <section className="mb-sp-md">
            <h3 className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider mb-sp-sm">
              Filter by Teacher
            </h3>
            <div className="flex flex-wrap gap-2">
              {teachers.map((teacher) => (
                <TeacherFilterCheckbox
                  key={teacher.id}
                  name={teacher.name}
                  checked={selectedTeachers.has(teacher.id)}
                  onChange={(checked) => toggleTeacher(teacher.id, checked)}
                />
              ))}
            </div>
          </section>
        )}

        {/* Recently Accessed */}
        {recentMaterials.length > 0 && (
          <section className="mb-sp-lg">
            <SectionHeader title="Recently Added" />
            <div className="grid grid-cols-1 md:grid-cols-4 gap-sp-sm">
              {recentMaterials.map((item) => (
                <RecentlyAccessedCard
                  key={item.id}
                  name={item.name}
                  accessedAt={formatDate(item.uploadedAt, { withYear: true })}
                  type={item.fileType}
                />
              ))}
            </div>
          </section>
        )}

        {/* All Materials */}
        <section>
          <div className="flex items-center justify-between mb-sp-sm">
            <h3 className="font-headline-md text-headline-md text-on-surface">All Materials</h3>
            <ViewToggle view={view} onChange={setView} />
          </div>

          {materialsApi.error ? (
            <ErrorState message={materialsApi.error.message} onRetry={materialsApi.reload} />
          ) : totalCount === 0 ? (
            <EmptyState
              icon="folder_off"
              title="No materials found"
              description="Try a different course, teacher, or search term."
            />
          ) : view === 'list' ? (
            <MaterialsTable
              materials={tableMaterials}
              onDownload={handleDownload}
              pagination={{
                currentPage: safePage,
                totalPages,
                onPageChange: setPage,
                summary: `Showing ${paginatedMaterials.length} of ${totalCount} materials`,
              }}
            />
          ) : (
            <div className="bg-white rounded-xl ambient-shadow border border-outline-variant/10 overflow-hidden">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-sp-sm p-sp-md">
                {tableMaterials.map((mat) => (
                  <RecentlyAccessedCard
                    key={mat.id}
                    name={mat.name}
                    accessedAt={`${mat.course} · ${mat.owner}`}
                    type={mat.type}
                    onClick={() => handleDownload(mat)}
                  />
                ))}
              </div>
              <Pagination
                currentPage={safePage}
                totalPages={totalPages}
                onPageChange={setPage}
                summary={`Showing ${paginatedMaterials.length} of ${totalCount} materials`}
              />
            </div>
          )}
        </section>
      </div>
    </AppLayout>
  );
}
