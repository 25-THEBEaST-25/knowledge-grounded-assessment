# Performance

What was measured, on what, what was changed because of it, and what these figures do not show. Every figure on this page came
out of `backend/scripts/benchmark.py`.

## Method

The script makes a class on a database of its own through the application's own routes: materials, approval, roster, an answer sheet
for each student and assessment, reading, evaluation, a person's marks, publication, and a course plan with two COs and two POs.
Then it asks a real web server (Uvicorn, one worker, on the same computer) for each page 2 times unmeasured and 30 times
measured, one request after the other. It records the median, the 95th percentile, and how many queries each request sends to the
database (the session check included).

| | |
| --- | --- |
| Real | the application, its routes and rules, SQLite at the current schema, the files |
| Faked | text recognition and Gemini (both answer at once); there is no search index |
| Class | 3 assessments of 5 questions, each with a published sheet from every student |
| Computer | Apple M5, 16 GB, macOS 27.3, Python 3.13.12, 30 December 2026 |
| Load | the computer was busy with other work (load average 6 to 8), so times vary from run to run |

**The number of queries is exact and does not depend on the computer. The times are only a hint**: some pages that nobody changed
took half as long in the second of two runs.

## Reading, 30 and 120 students

Milliseconds, after the changes below.

| Page | Queries (30 / 120) | Median (30 / 120) | 95th percentile (30 / 120) |
| --- | --- | --- | --- |
| Assessments of a teacher | 5 / 5 | 2.9 / 2.8 | 3.7 / 3.4 |
| Assessment page | 20 / 20 | 5.9 / 6.6 | 8.3 / 8.1 |
| Submission list and review queue | 17 / 17 | 10.9 / 30.1 | 14.5 / 95.2 |
| Review page of one sheet | 127 / 127 | 20.7 / 16.4 | 24.3 / 18.3 |
| Roster | 8 / 8 | 4.2 / 4.2 | 4.8 / 5.0 |
| Audit log (200 rows) | 11 / 11 | 10.1 / 11.1 | 12.6 / 12.5 |
| Distribution of one assessment | 13 / 13 | 9.1 / 13.3 | 13.9 / 14.9 |
| Faculty overview | 4 / 4 | 3.6 / 2.7 | 4.6 / 3.7 |
| Course comparison | 16 / 16 | 15.7 / 34.6 | 19.6 / 91.9 |
| Course plan | 9 / 9 | 3.8 / 2.6 | 4.5 / 3.7 |
| Course plan: questions | 7 / 7 | 4.6 / 3.0 | 5.4 / 4.5 |
| Course plan: attainment | 15 / 15 | 15.3 / 34.3 | 18.1 / 91.8 |
| Course plan: PO attainment | 17 / 17 | 15.4 / 33.4 | 18.7 / 92.5 |
| Course plan: distribution | 12 / 12 | 13.3 / 33.5 | 16.2 / 94.7 |
| Course plan: students (first 50) | 13 / 13 | 16.7 / 40.6 | 19.8 / 113.7 |
| Programme attainment | 19 / 19 | 13.6 / 42.1 | 21.1 / 113.9 |
| CSV: CO attainment | 21 / 21 | 14.0 / 35.7 | 15.6 / 97.5 |
| CSV: PO attainment | 23 / 23 | 14.8 / 35.9 | 15.8 / 96.5 |
| CSV: students | 31 / 31 | 23.7 / 67.2 | 24.9 / 133.4 |
| Student: assessments | 19 / 19 | 3.4 / 3.4 | 4.5 / 4.6 |
| Student: one assessment | 10 / 10 | 2.2 / 2.2 | 3.0 / 3.3 |
| Student: results | 11 / 11 | 3.4 / 3.2 | 4.7 / 4.2 |
| Student: progress | 10 / 10 | 4.0 / 3.8 | 6.1 / 5.4 |
| Student: notices | 3 / 3 | 1.5 / 1.4 | 2.2 / 1.7 |

**The pages over a whole class have a slow request now and then** (about 90 instead of 35 ms). It is Python's garbage collector: with it
switched off, the 95th percentile of attainment for 120 students was 32 ms at a median of 30. Nothing was changed for it.

## Uploading

Sheets of 1.9 MB from 20 new students into one assessment, first one after the other, then 5 at the same time:

| | Median, one at a time | Median, 5 at once | 95th percentile, 5 at once | Sheets a second, 5 at once |
| --- | --- | --- | --- | --- |
| 30 students already there | 13.5 ms | 65.2 ms | 72.0 ms | 76 |
| 120 students already there | 10.9 ms | 49.3 ms | 58.3 ms | 98 |

Uploads into one assessment wait for each other, by design, so five at once take five times as long each, and none is refused. A PDF or
a Word file takes longer: it is checked in a process of its own. A virus scan, if switched on, is not in these figures.

## What was changed

These pages asked the database again for every student, question or result. Now the number of queries stays the same:

| Page | It grew with | Queries before | Queries after | Median before | Median after |
| --- | --- | --- | --- | --- | --- |
| Roster, 30 students | students | 37 | 8 | 6.6 ms | 4.2 ms |
| Roster, 120 students | students | 127 | 8 | 20.3 ms | 4.2 ms |
| Assessment page, 5 questions | questions | 44 | 20 | 7.4 ms | 6.6 ms |
| Assessment page, 20 questions | questions | 134 | 20 | 19.4 ms | 7.5 ms |
| A student's results, 3 assessments of 5 questions | results and questions | 391 | 11 | 63.9 ms | 3.2 ms |
| A student's results, 9 assessments of 5 questions | results and questions | 1165 | 11 | 175.8 ms | 6.4 ms |
| A student's results, 3 assessments of 20 questions | results and questions | 1516 | 11 | 235.7 ms | 7.1 ms |

The answers are the same, byte for byte: the old and the new code were compared on one database, with marks and maxima as older versions left
them. No mark is kept in a cache: every page still reads them from the database each time. `backend/tests/test_query_counts.py`
fails if one of these numbers grows again.

## What still grows

- **Review page of one sheet: about 22 queries for each question** (127 with 5 questions; 457 with 20, median 61.5 ms). It does not grow with the class.
  Left alone: it is fast enough on one computer, and its queries are the rules that decide which marks count.
- **A student's assessment list: 4 queries for each assessment** (19 with 3 assessments, 43 with 9; 7.5 ms).

On a PostgreSQL server on another computer every query also costs a trip over the network, so these two are the first to look at if a
page is slow there.

## What these figures do not show

- **Reading and evaluating an answer sheet**, which take most of the time in real use: seconds for each page and each call to Gemini.
- **PostgreSQL.** Everything above is SQLite. The script can measure PostgreSQL; nobody has yet.
- **A network, a browser, HTTPS, the reverse proxy**, or a server with less memory than this computer.
- **Many people at the same time.** Pages were read one after the other; only uploads were sent at once.
- Years of data: the database held one class and three assessments.

## Repeating it

```bash
python -m backend.scripts.benchmark                                   # 30 and 120 students, about 3 minutes
python -m backend.scripts.benchmark --students 5 --questions 20 --uploads 0
python -m backend.scripts.benchmark --json result.json                # the figures as a file too
python -m backend.scripts.benchmark --postgres-url postgresql+psycopg://user:password@localhost:5432/empty_database
```

It never uses your database, files, keys or `.env`. SQLite and the files are in a temporary folder that is deleted at the end. A
PostgreSQL database has to be named on the command line and must be **empty**: with one table in it, the script refuses. It is
emptied again afterwards. In the output, `<- queries grow` marks a page that needs more queries for the larger class.
