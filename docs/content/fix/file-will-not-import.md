# A file will not import

Studio names the step that failed and keeps your answers. When one row caused it, the message starts with the line number and ends with the value.

| What you see | Cause | Fix |
| --- | --- | --- |
| The time has no time zone; choose the time zone of the file | The times do not say where they were recorded | Choose the time zone on the **Columns** step |
| The time does not exist in this time zone | The clocks went forward over that time | Check the time zone you chose |
| This side code has no meaning yet | A side value has not been explained | Say which code is the buyer and which the seller |
| is not a number with a decimal comma | A decimal comma was chosen for a file without one | Turn the option off |
| Expected … columns but found … | A row has a different number of fields | Fix the row, or choose to skip bad rows |
| The file is cut off or damaged | The download or copy stopped early | Get the file again |
| This file has every single order (L3). FinThesis supports trades and L2 depth. | The file lists individual orders | Use trades or L2 depth |
| The file has more than 200 symbols. Choose the symbols to import. | Too many symbols for one import | Choose fewer symbols |
| This Engine cannot read your own files yet. Run ft engine build normalize. | The Engine is older than this feature | Run that command |
| The uploaded file is gone. Choose it again. | The temporary copy was removed | Choose the file again |

## Check that it worked

The file appears in **Datasets** only after every step has passed. Open it and compare the first and last rows and the period with what you expect.

## Related

- [Add your own data](../workflows/acquisition/add-data.mdx)
