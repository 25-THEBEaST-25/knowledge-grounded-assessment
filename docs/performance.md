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
| Load | the computer was busy with other work (load average 5 to 8), so times vary from run to run |

**The number of queries is exact and does not depend on the computer. The times are only a hint**: some pages that nobody changed
took half as long in the second of two runs.

## Reading, 30 and 120 students

Milliseconds, after the changes below.

| Page | Queries (30 / 120) | Median (30 / 120) | 95th percentile (30 / 120) |
| --- | --- | --- | --- |
| Assessments of a teacher | 5 / 5 | 1.6 / 1.9 | 2.3 / 2.5 |
| Assessment page | 20 / 20 | 4.6 / 4.1 | 7.2 / 7.1 |
| Submission list and review queue | 17 / 17 | 9.3 / 27.4 | 14.2 / 90.9 |
| Review page of one sheet | 127 / 127 | 17.7 / 17.8 | 22.3 / 22.5 |
| Roster | 8 / 8 | 2.8 / 4.2 | 3.8 / 6.7 |
| Audit log (200 rows) | 11 / 11 | 7.4 / 11.9 | 12.8 / 18.0 |
| Distribution of one assessment | 13 / 13 | 6.8 / 13.7 | 10.9 / 19.9 |
| Faculty overview | 4 / 4 | 2.1 / 2.6 | 3.3 / 4.4 |
| Course comparison | 17 / 17 | 13.7 / 39.1 | 19.6 / 108.4 |
| Course plan | 10 / 10 | 2.8 / 2.7 | 3.9 / 3.8 |
| Course plan: questions | 7 / 7 | 3.4 / 3.3 | 5.0 / 5.1 |
| Course plan: attainment | 16 / 16 | 12.6 / 37.6 | 18.5 / 102.5 |
| Course plan: PO attainment | 18 / 18 | 12.5 / 37.7 | 18.7 / 107.6 |
| Course plan: distribution | 12 / 12 | 11.7 / 35.1 | 17.5 / 104.5 |
| Course plan: students (first 50) | 14 / 14 | 12.9 / 38.3 | 19.0 / 111.3 |
| Programme attainment | 20 / 20 | 13.6 / 38.7 | 19.2 / 111.2 |
| CSV: CO attainment | 22 / 22 | 15.3 / 40.5 | 21.6 / 114.5 |
| CSV: PO attainment | 24 / 24 | 15.3 / 40.1 | 20.6 / 113.2 |
| CSV: students | 33 / 33 | 26.2 / 73.9 | 31.1 / 150.6 |
| Student: assessments | 19 / 19 | 3.5 / 3.7 | 5.4 / 5.2 |
| Student: one assessment | 10 / 10 | 2.3 / 2.4 | 4.1 / 3.4 |
| Student: results | 11 / 11 | 3.3 / 4.0 | 5.6 / 5.7 |
| Student: progress | 10 / 10 | 4.1 / 4.1 | 7.3 / 7.0 |
| Student: notices | 3 / 3 | 1.3 / 1.3 | 1.8 / 2.0 |

**The pages over a whole class have a slow request now and then** (about 90 to 150 instead of 30 to 75 ms). It is Python's garbage collector: with it
switched off, the 95th percentile of attainment for 120 students was 32 ms at a median of 30. Nothing was changed for it.

## Uploading

Sheets of 1.9 MB from 20 new students into one assessment, first one after the other, then 5 at the same time:

| | Median, one at a time | Median, 5 at once | 95th percentile, 5 at once | Sheets a second, 5 at once |
| --- | --- | --- | --- | --- |
| 30 students already there | 11.3 ms | 51.3 ms | 56.8 ms | 97 |
| 120 students already there | 10.6 ms | 50.8 ms | 58.3 ms | 95 |

Uploads into one assessment wait for each other, by design, so five at once take five times as long each, and none is refused. A PDF or
a Word file takes longer: it is checked in a process of its own. A virus scan, if switched on, is not in these figures.

## Many people at once

Everybody asks for 40 pages, one after the other without a pause. Nine in ten are students reading their own pages, one in ten is a teacher's window. Real people read before
they click, so 40 people here load the server like many more. 31 December 2026, the same computer, SQLite, one worker, a class of 120.

| People | Median | 95th percentile | Requests a second | Refused |
| --- | --- | --- | --- | --- |
| 10 | 29 ms | 76 ms | 169 | 0 |
| 40 | 168 ms | 338 ms | 135 | 0 |
| 100 | 553 ms | 1.6 s | 64 | 0 |

The people run in the same process as the server and take part of its time, so a server of its own would do better. The one worker is the limit: with more people everybody waits
longer, and nobody is turned away.

## What was changed

Measured before and after that change alone. These pages asked the database again for every student, question or result. Now the number of queries stays the same:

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
- **Many people uploading and evaluating while others read.** The crowd above only reads.
- Years of data: the database held one class and three assessments.

## Repeating it

```bash
python -m backend.scripts.benchmark                                   # 30 and 120 students, about 3 minutes
python -m backend.scripts.benchmark --students 5 --questions 20 --uploads 0
python -m backend.scripts.benchmark --json result.json                # the figures as a file too
python -m backend.scripts.benchmark --students 120 --repeat 10 --uploads 0 --people 10 40 100   # many people at once
python -m backend.scripts.benchmark --postgres-url postgresql+psycopg://user:password@localhost:5432/empty_database
```

It never uses your database, files, keys or `.env`. SQLite and the files are in a temporary folder that is deleted at the end. A
PostgreSQL database has to be named on the command line and must be **empty**: with one table in it, the script refuses. It is
emptied again afterwards. In the output, `<- queries grow` marks a page that needs more queries for the larger class.
