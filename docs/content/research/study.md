---
title: Study
description: The people and books on the Study page, and how to suggest, correct or remove one.
---

# Study

**Study**, next to Papers, lists a few people and books worth studying. Open a
person or a book to see why it is there, with a link for every reason.

There are two kinds of entry. Some pass a rule that you can check. **Our picks**
are FinThesis's own opinion. So are "Start here", "What to learn" and "Keep in
mind".

Nothing is requested from the internet when the page opens. Your notes stay on
your computer and are not part of any project.

## The rules

- **A book** needs at least three universities. A course taught by one of the
  book's authors does not count, and two courses at one university count once.
  A course list counts only if it was found by searching for a course topic,
  never for a book title or an author.
- **A person** needs two independent sources: each award giver once, and one for
  having a book that passed. A winner's own page is not a source.

**How we chose** on the page says what the study may have missed. **See the full
study** copies the study notebook and its files into one of your projects, where
you can repeat every count.

## Suggest an entry

Open **Report a problem** and send the same proof the rules ask for:

- for a book, links to course or reading lists at three universities, and the
  words you searched for to find each one;
- for a person, links to two independent sources.

Proof comes from the university's or award giver's own page where there is one.
A link to a shop, a copy of a book or a file-sharing site is not used.

## Correct or remove an entry

If something is wrong, or you are listed and do not want to be, open **Report a
problem** and say which entry. We correct or remove it on request, without
discussion. You do not need to give a reason.

A report is public on GitHub. Leave private details out of it.

## Dates

The page shows the date of the last check. After a year it says **Checked more
than a year ago**. A later study is added beside the earlier one, which is kept.

## For maintainers

The page reads `forge/study/study.toml` (our words) and the newest dated folder in
`forge/study/` (the facts). To remove an entry, delete it from `study.toml` and
set `on_page` to `no` in `books.csv` or `people.csv`, with a `decision_note` that
gives no reason the person did not agree to. If they ask for their data to go,
delete their rows too. Then run the tests in `forge/tests/unit/study`, which fail
while the page, the notebook and the README disagree.
