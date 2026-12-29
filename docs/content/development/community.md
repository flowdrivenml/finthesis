# Community on GitHub Discussions

People meet through the question they work on. There is no FinThesis server, account or message system: posts live in [GitHub Discussions](https://github.com/flowdrivenml/finthesis/discussions). Studio helps to write one and to find others.

## The parts

| Part | Where |
| --- | --- |
| Kinds, topics, rules, repository | `forge/studio/community.json`, shared by Studio and the job. A test keeps the forms in step |
| Post forms | `.github/DISCUSSION_TEMPLATE/`, one file for each category, named after the category's address |
| Job | `.github/workflows/community.yml` and `.github/scripts/community_list.py` |
| Public list | `posts.json` on the branch `community-list`, made new on every run |
| Studio's server | `forge/studio/community.py`, and the text check in `community_check.py` |
| Page | `studio/src/projects/ShareResearch.tsx` and `Others.tsx` |
| Tests | `forge/tests/unit/studio/test_community_job.py`, `forge/tests/integration/test_studio_community.py`, `studio/tests/community.browser.mts` |

## Promises to keep

- Studio sends nothing by itself. It opens GitHub's own form, and the person presses the last button.
- Studio asks GitHub only after a click. It downloads the whole list and searches it on the computer: no topic or project name is sent.
- A post carries a description of the data (source, market, kind, months) and never rows, files, folders or sizes. The person's own files are described without any name.
- A key or password cannot be passed over. Other findings can, after the person says so. The check does not claim to find everything.
- Text from others is data. The job never puts it into a command, and Studio shows it as plain text. Only addresses of this repository's discussions are opened.
- No invented people or posts, no likes, rankings, profiles or private messages.
- The list holds kind, topic, title, address, author's public name, date, replies and last activity. No post text. A post with the label `not-in-studio` is left out.

## Set up the repository

Discussions is already switched on.

1. Open **Discussions**, then the pencil beside **Categories**. Make these four with exactly these names, because a form is matched to its category by name. Keep **Announcements** and delete the other default categories.

   | Name | Format | Description |
   | --- | --- | --- |
   | Research | Open-ended discussion | What you tested and what came out. Failed ideas are welcome |
   | Questions | Question and answer | Ask anything about research or FinThesis |
   | Looking for a partner | Open-ended discussion | Find someone who works on the same thing |
   | Ideas for FinThesis | Open-ended discussion | What should we build next? |

2. Open **Issues**, then **Labels**. Make `Crypto`, `Stocks`, `Futures`, `Options`, `Funding and liquidations`, `Order books`, `Strategy testing`, `Machine learning`, `Risk`, `Data problems` and `not-in-studio`.
3. Check **Settings**, **Actions**, **General**: Actions must be allowed to run.
4. Merge. The forms and the job work only from `main`.
5. Under **Actions**, run **Community list** once, so that the list exists.
6. Post the welcome text in Announcements and pin it.
7. Post one real piece of research. Check that it gets its label, and after a few minutes that **Look for new posts** in Studio finds it.

GitHub stops scheduled jobs in a public repository after 60 days without activity. Turn it on again under **Actions**.

## Only to be tried after merging

GitHub offers no way to try these before the files are on `main`.

- **Filling in the form from the address.** GitHub documents it for issue forms (`category`, `title` and one parameter for each field `id`) but says nothing for discussion forms. Studio always copies the whole text too. If fields stay empty, say so under the button or stop sending them in `compose`.
- **The topic in the post.** The job reads the first `### Topic` heading that GitHub writes from the form. That layout is not documented. If no label appears, look at the post's Markdown and adjust `chosen`.
- **Rights of the job.** It asks for `contents: write` and `discussions: write`. If adding the label is refused, the run is marked failed and the list is still written.
- **Branch rules.** A rule that covers every branch would stop the job from writing `community-list`.

## Not built

- **Try it yourself.** It waits for `feat/project-code` to be in `main`, and no button is shown for it. The plan: import the person's project from the post's **Code** link with the existing import and its trust step, show which data it needs and fetch it through Get data with the reader's own account, run it, compare with **Same answer?**, and prepare a reply (same or different, rows, tolerance, dates) that the reader posts. The list needs the code address for this, which it does not carry today. Say "two people got the same answer" only once that can really be counted.
- **Data from reviewed notebooks.** The share window describes datasets that the project lists, as Get data and My data record them. A notebook made with **Use in Research** holds its selection inside the notebook, and that is not read.
