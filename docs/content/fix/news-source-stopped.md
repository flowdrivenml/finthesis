# A news source stopped working

One failing source does not stop the others. Studio waits longer after each failure, then tries again.

| What you see | Cause | Fix |
| --- | --- | --- |
| The source could not be reached. | No connection, or the source is down | Check your connection, then select **Check now** |
| The source answered with error 403. | The source refuses requests from your network or region | Switch the source off under **Sources** |
| The source asked Studio to come back later. | Too many requests | Wait; Studio obeys the pause |
| … sent an answer Studio could not read. | The source changed its format | Update FinThesis, and switch the source off meanwhile |
| Binance refused the key or the connection dropped. | A wrong key, or the connection closed | Save the key again under **Sources** |
| Studio does not read addresses on this computer or network. | Your feed points to a private address | Use a public `https` address |

## Check that it worked

The message disappears and **Sources** shows a new "Last checked" time.

## Related

- [Follow market news](../workflows/news.mdx)
