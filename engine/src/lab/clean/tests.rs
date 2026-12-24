use super::*;
use flate2::{Compression, read::GzDecoder, write::GzEncoder};
use std::{io::Write, path::PathBuf};

const TRADES: &str = "time,price,qty,side,id\n\
    1709649000000000001,170.10,5,buy,a\n\
    1709649000000000002,170.11000000000000000001,7,sell,b\n\
    1709649000000000003,170.12,1,buy,c\n";

struct Work(tempfile::TempDir);
impl Work {
    fn new() -> Self {
        Self(tempfile::tempdir().unwrap())
    }
    fn file(&self, name: &str, bytes: &[u8]) -> PathBuf {
        let path = self.0.path().join(name);
        std::fs::write(&path, bytes).unwrap();
        path
    }
    fn inspect(&self, path: &std::path::Path) -> Result<Inspection> {
        inspect(&request(path, None, None))
    }
    fn answers(&self, path: &std::path::Path) -> Answers {
        self.inspect(path).unwrap().answers
    }
    fn clean(&self, path: &std::path::Path, answers: Answers) -> Result<(Report, PathBuf)> {
        let output = self.0.path().join(format!(
            "out-{}",
            std::fs::read_dir(self.0.path()).unwrap().count()
        ));
        clean(&request(path, Some(answers), Some(output.clone()))).map(|r| (r, output))
    }
}

fn request(path: &std::path::Path, answers: Option<Answers>, output: Option<PathBuf>) -> Request {
    Request {
        input: path.into(),
        output,
        answers,
        data: None,
        limits: RequestLimits::default(),
        scratch: None,
    }
}

fn gz(bytes: &[u8]) -> Vec<u8> {
    let mut e = GzEncoder::new(Vec::new(), Compression::fast());
    e.write_all(bytes).unwrap();
    e.finish().unwrap()
}

fn tar_of(members: &[(&str, &[u8])]) -> Vec<u8> {
    let mut builder = tar::Builder::new(Vec::new());
    for (name, bytes) in members {
        let mut header = tar::Header::new_gnu();
        header.set_size(bytes.len() as u64);
        header.set_mode(0o644);
        // Written directly so hostile names are not refused by the writer.
        header.as_old_mut().name[..name.len()].copy_from_slice(name.as_bytes());
        header.set_cksum();
        builder.append(&header, *bytes).unwrap();
    }
    builder.into_inner().unwrap()
}

fn zip_of(members: &[(&str, &[u8])]) -> Vec<u8> {
    let mut writer = zip::ZipWriter::new(std::io::Cursor::new(Vec::new()));
    for (name, bytes) in members {
        writer
            .start_file(*name, zip::write::SimpleFileOptions::default())
            .unwrap();
        writer.write_all(bytes).unwrap();
    }
    writer.finish().unwrap().into_inner()
}

fn text_of(path: &std::path::Path) -> String {
    let mut out = String::new();
    std::io::Read::read_to_string(
        &mut GzDecoder::new(std::fs::File::open(path).unwrap()),
        &mut out,
    )
    .unwrap();
    out
}

#[test]
fn every_wrapper_gives_the_same_trades() {
    let work = Work::new();
    let plain = TRADES.as_bytes();
    let tar = tar_of(&[("BTC.csv", plain)]);
    let mut zst = zstd::Encoder::new(Vec::new(), 1).unwrap();
    zst.write_all(plain).unwrap();
    let mut bz = bzip2::write::BzEncoder::new(Vec::new(), bzip2::Compression::fast());
    bz.write_all(plain).unwrap();
    let mut xz =
        lzma_rust2::XzWriter::new(Vec::new(), lzma_rust2::XzOptions::with_preset(1)).unwrap();
    xz.write_all(plain).unwrap();
    let mut lz4 = lz4_flex::frame::FrameEncoder::new(Vec::new());
    lz4.write_all(plain).unwrap();
    let nested = gz(&tar_of(&[("day/BTC.csv.gz", &gz(plain))]));
    let cases: Vec<(&str, Vec<u8>)> = vec![
        ("plain", plain.to_vec()),
        ("tsv", TRADES.replace(',', "\t").into_bytes()),
        ("pipe", TRADES.replace(',', "|").into_bytes()),
        ("gz", gz(plain)),
        // The name lies; the content decides.
        ("lies.csv", gz(plain)),
        ("zst", zst.finish().unwrap()),
        ("bz2", bz.finish().unwrap()),
        ("xz", xz.finish().unwrap()),
        ("lz4", lz4.finish().unwrap()),
        ("zip", zip_of(&[("BTC.csv", plain), ("LICENSE", b"text")])),
        ("tar", tar),
        ("nested", nested),
    ];
    let mut first = None;
    for (name, bytes) in cases {
        let path = work.file(name, &bytes);
        let answers = work.answers(&path);
        let (report, out) = work
            .clean(&path, answers)
            .unwrap_or_else(|e| panic!("{name}: {e}"));
        assert_eq!(report.measured.symbols.len(), 1, "{name}");
        let text = text_of(&out.join("0.csv.gz"));
        assert!(
            text.contains("170.11000000000000000001,7,sell,b"),
            "{name}: {text}"
        );
        assert_eq!(*first.get_or_insert_with(|| text.clone()), text, "{name}");
    }
}

#[test]
fn cut_off_files_are_errors_and_leave_nothing() {
    let work = Work::new();
    let mut zipped = gz(TRADES.repeat(100).as_bytes());
    zipped.truncate(zipped.len() - 12);
    let tar = tar_of(&[("a.csv", TRADES.as_bytes())]);
    let mut lz4 = lz4_flex::frame::FrameEncoder::new(Vec::new());
    lz4.write_all(TRADES.repeat(100).as_bytes()).unwrap();
    let mut lz4 = lz4.finish().unwrap();
    // Only the end mark is missing: every block is whole.
    lz4.truncate(lz4.len() - 4);
    for (name, bytes) in [
        ("cut.gz", zipped),
        ("cut.lz4", lz4),
        ("cut.csv", TRADES.as_bytes()[..TRADES.len() - 9].to_vec()),
        ("cut.tar", tar[..700].to_vec()),
    ] {
        let path = work.file(name, &bytes);
        let mut answers = work.answers(&work.file("good.csv", TRADES.as_bytes()));
        answers.skip_bad_rows = false;
        assert!(work.clean(&path, answers).is_err(), "{name}");
    }
    let leftovers: Vec<_> = std::fs::read_dir(work.0.path())
        .unwrap()
        .filter(|e| e.as_ref().unwrap().path().is_dir())
        .collect();
    assert!(leftovers.is_empty(), "{leftovers:?}");
}

#[test]
fn newest_first_is_sorted_and_bad_rows_are_named() {
    let work = Work::new();
    let mut lines: Vec<&str> = TRADES.lines().skip(1).collect();
    lines.reverse();
    let reversed = format!("time,price,qty,side,id\n{}\n", lines.join("\n"));
    let path = work.file("newest.csv", reversed.as_bytes());
    let (report, out) = work.clean(&path, work.answers(&path)).unwrap();
    assert_eq!(report.measured.sorted.descending, 2);
    let text = text_of(&out.join("0.csv.gz"));
    let ids: Vec<&str> = text
        .lines()
        .skip(1)
        .map(|l| l.rsplit(',').next().unwrap())
        .collect();
    assert_eq!(ids, ["a", "b", "c"]);

    let bad = TRADES.replace("170.12", "oops");
    let path = work.file("bad.csv", bad.as_bytes());
    let mut answers = work.answers(&path);
    let error = work.clean(&path, answers.clone()).unwrap_err();
    assert_eq!(
        (error.code, error.line, error.value.as_deref()),
        ("bad_row", Some(4), Some("oops"))
    );
    answers.skip_bad_rows = true;
    let (report, _) = work.clean(&path, answers).unwrap();
    assert_eq!(
        (report.measured.skipped, report.measured.symbols[0].rows),
        (1, 2)
    );
}

#[test]
fn duplicates_are_reported_not_removed_and_unknown_side_is_not_guessed() {
    let work = Work::new();
    let text = format!("{TRADES}1709649000000000004,170.12,1,buy,c\n");
    let path = work.file("dup.csv", text.as_bytes());
    let (report, out) = work.clean(&path, work.answers(&path)).unwrap();
    let symbol = &report.measured.symbols[0];
    assert_eq!((symbol.rows, symbol.duplicate_trade_ids), (4, 1));
    assert_eq!(text_of(&out.join("0.csv.gz")).lines().count(), 5);

    let path = work.file(
        "noside.csv",
        b"time,price,size\n1709649000000000001,1.5,2\n",
    );
    let (report, out) = work.clean(&path, work.answers(&path)).unwrap();
    assert_eq!(
        (
            report.measured.symbols[0].buys,
            report.measured.symbols[0].sells
        ),
        (0, 0)
    );
    assert!(text_of(&out.join("0.csv.gz")).contains(",unknown"));
}

#[test]
fn symbols_are_never_mixed() {
    let work = Work::new();
    let text = "time,symbol,price,size\n\
        1709649000000000001,AAA,1,2\n1709649000000000002,BBB,3,4\n1709649000000000003,AAA,5,6\n";
    let path = work.file("two.csv", text.as_bytes());
    let mut answers = work.answers(&path);
    let (report, out) = work.clean(&path, answers.clone()).unwrap();
    assert_eq!(report.measured.symbols.len(), 2);
    assert_eq!(text_of(&out.join("1.csv.gz")).lines().count(), 2);
    answers.symbols = vec!["BBB".into()];
    let (report, _) = work.clean(&path, answers).unwrap();
    assert_eq!(report.measured.symbols.len(), 1);
    assert_eq!(report.measured.symbols[0].total_size.to_string(), "4");
}

#[test]
fn hostile_archives_are_refused() {
    let work = Work::new();
    let data = TRADES.as_bytes();
    let answers = work.answers(&work.file("good.csv", data));

    let mut link = tar::Builder::new(Vec::new());
    let mut header = tar::Header::new_gnu();
    header.set_entry_type(tar::EntryType::Symlink);
    header.set_size(0);
    link.append_link(&mut header, "x.csv", "/etc/passwd")
        .unwrap();

    let mut deep = data.to_vec();
    for _ in 0..12 {
        deep = gz(&deep);
    }
    for (name, bytes) in [
        ("up.tar", tar_of(&[("../evil.csv", data)])),
        ("root.tar", tar_of(&[("/tmp/evil.csv", data)])),
        ("up.zip", zip_of(&[("../evil.csv", data)])),
        ("link.tar", link.into_inner().unwrap()),
        ("deep.gz", deep),
    ] {
        let path = work.file(name, &bytes);
        assert!(work.clean(&path, answers.clone()).is_err(), "{name}");
    }

    let bomb = work.file("bomb.gz", &gz(&vec![b'1'; 8 << 20]));
    let mut small = request(
        &bomb,
        Some(answers.clone()),
        Some(work.0.path().join("bomb")),
    );
    small.limits.unpacked_bytes = Some(1 << 20);
    assert_eq!(clean(&small).unwrap_err().code, "limit");

    let many = work.file("many.zip", &zip_of(&[("a.csv", data), ("b.csv", data)]));
    let mut few = request(
        &many,
        Some(answers.clone()),
        Some(work.0.path().join("many")),
    );
    few.limits.members = Some(1);
    assert_eq!(clean(&few).unwrap_err().code, "limit");

    let long = work.file(
        "long.csv",
        format!("time,price,qty,side,id\n{}\n", "1".repeat(5000)).as_bytes(),
    );
    let mut short = request(&long, Some(answers), Some(work.0.path().join("long")));
    short.limits.record_bytes = Some(1000);
    assert_eq!(clean(&short).unwrap_err().code, "limit");
}

#[test]
fn l3_is_refused_with_the_stated_message() {
    let work = Work::new();
    let path = work.file(
        "l3.csv",
        b"ts_ns,order_id,action,side,price,size\n1,7,add,bid,1,1\n",
    );
    let error = work.inspect(&path).unwrap_err();
    assert_eq!(error.message, L3_MESSAGE);
}

#[test]
fn an_existing_output_is_never_replaced() {
    let work = Work::new();
    let path = work.file("good.csv", TRADES.as_bytes());
    let answers = work.answers(&path);
    let output = work.0.path().join("taken");
    std::fs::create_dir(&output).unwrap();
    assert!(clean(&request(&path, Some(answers), Some(output))).is_err());
}

#[test]
fn a_capital_s_holding_buy_and_sell_is_the_side_not_the_symbol() {
    let work = Work::new();
    let path = work.file(
        "socket.jsonl",
        b"{\"data\":[{\"T\":1704067200000,\"p\":\"42480.46\",\"v\":\"0.046\",\"S\":\"Sell\"}]}\n\
          {\"data\":[{\"T\":1704067201000,\"p\":\"42480.40\",\"v\":\"0.120\",\"S\":\"Buy\"}]}\n",
    );
    let answers = work.answers(&path);
    assert_eq!(answers.columns.symbol, None);
    assert!(answers.columns.side.is_some_and(|c| c.ends_with('S')));
}

#[test]
fn a_recording_of_trades_and_books_keeps_the_two_apart() {
    let work = Work::new();
    let path = work.file(
        "mixed.jsonl",
        b"{\"topic\":\"orderbook\",\"ts\":1704067200000,\"data\":{\"b\":[[\"1.0\",\"2\"]],\"a\":[[\"1.1\",\"3\"]]}}\n\
          {\"topic\":\"publicTrade\",\"data\":[{\"T\":1704067201000,\"p\":\"1.05\",\"v\":\"1\",\"S\":\"Buy\"}]}\n",
    );
    let answers = work.answers(&path);
    assert_eq!(answers.data, DataKind::Trades);
    assert_eq!(answers.message_value.as_deref(), Some("publicTrade"));
    assert_eq!(answers.columns.bids, None);
}
