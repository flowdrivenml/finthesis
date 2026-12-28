/** For people who exported a file from Dukascopy's website themselves. */
export default function DukascopyNotes() {
  return (
    <section className="panel pad stack" aria-label="Files from Dukascopy">
      <h2>Files from Dukascopy</h2>
      <p>
        FinThesis cannot read these files yet. It needs a real example of their
        first lines before it can read them without guessing.
      </p>
      <p>
        When you export, note the time zone (GMT or local) and, for bars,
        whether the prices are bid or ask. Its volume is the amount offered, not
        the amount traded.
      </p>
      <p>
        <a
          href="https://www.dukascopy.com/swiss/english/marketwatch/historical/"
          target="_blank"
          rel="noreferrer"
        >
          Dukascopy’s historical data page
        </a>
        . You download the file yourself: FinThesis never does. Dukascopy’s data
        is for your own, non-commercial use.
      </p>
    </section>
  );
}
