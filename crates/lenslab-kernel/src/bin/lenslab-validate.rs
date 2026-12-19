//! Kernel validation harness: compares predicted values against reference data.
//!
//! Reads a CSV with header `time_s,reference_value,predicted_value` and an
//! optional `half_width` column. Reports bias, RMSE, MAE, and interval
//! coverage. This is an evaluation tool, not a physical-truth oracle.

use std::env;
use std::error::Error;

#[derive(Debug, Default)]
struct Options {
    input: Option<String>,
    kind: String,
    tolerance: Option<f64>,
}

fn usage() -> &'static str {
    "Usage: lenslab-validate --input residuals.csv [--kind scalar|position] [--tolerance T]\nCSV header: time_s,reference_value,predicted_value[,half_width]\nExit code 0 when RMSE <= tolerance (if provided); 1 when tolerance is exceeded."
}

fn parse_args(args: impl IntoIterator<Item = String>) -> Result<Options, String> {
    let mut options = Options {
        kind: "scalar".into(),
        ..Options::default()
    };
    let mut args = args.into_iter();
    while let Some(flag) = args.next() {
        let value = args
            .next()
            .ok_or_else(|| format!("missing value for {flag}"))?;
        match flag.as_str() {
            "--input" => options.input = Some(value),
            "--kind" => options.kind = value,
            "--tolerance" => {
                options.tolerance = Some(
                    value
                        .parse::<f64>()
                        .map_err(|_| format!("--tolerance must be a number, got {value:?}"))?,
                )
            }
            "--help" | "-h" => return Err(usage().into()),
            _ => return Err(format!("unknown option {flag}\n{}", usage())),
        }
    }
    if options.input.is_none() {
        return Err(usage().into());
    }
    if options.kind != "scalar" && options.kind != "position" {
        return Err("--kind must be scalar or position".into());
    }
    Ok(options)
}

struct Row {
    reference: f64,
    predicted: f64,
    half_width: Option<f64>,
}

fn parse(csv: &str) -> Result<Vec<Row>, String> {
    let mut lines = csv.lines().filter(|line| !line.trim().is_empty());
    let header = lines.next().ok_or("CSV input is empty")?;
    let columns: Vec<&str> = header.split(',').map(str::trim).collect();
    let has_width = columns.len() == 4 && columns[3] == "half_width";
    if columns.len() < 3
        || columns[0] != "time_s"
        || columns[1] != "reference_value"
        || columns[2] != "predicted_value"
    {
        return Err("expected header time_s,reference_value,predicted_value[,half_width]".into());
    }
    let mut rows = Vec::new();
    for (index, line) in lines.enumerate() {
        let fields: Vec<&str> = line.split(',').map(str::trim).collect();
        if fields.len() != if has_width { 4 } else { 3 } {
            return Err(format!("line {}: unexpected column count", index + 2));
        }
        let parse_number = |position: usize, name: &str| -> Result<f64, String> {
            let value = fields[position]
                .parse::<f64>()
                .map_err(|_| format!("line {}: {name} must be a number", index + 2))?;
            if !value.is_finite() {
                return Err(format!("line {}: {name} must be finite", index + 2));
            }
            Ok(value)
        };
        let _ = parse_number(0, "time_s")?;
        rows.push(Row {
            reference: parse_number(1, "reference_value")?,
            predicted: parse_number(2, "predicted_value")?,
            half_width: if has_width {
                Some(parse_number(3, "half_width")?)
            } else {
                None
            },
        });
    }
    if rows.is_empty() {
        return Err("no data rows found".into());
    }
    Ok(rows)
}

fn summarize(options: &Options, rows: &[Row]) -> (String, bool) {
    let count = rows.len() as f64;
    let mut sum_error = 0.0;
    let mut sum_abs = 0.0;
    let mut sum_squared = 0.0;
    let mut covered = 0usize;
    let mut width_rows = 0usize;
    for row in rows {
        let error = row.predicted - row.reference;
        sum_error += error;
        sum_abs += error.abs();
        sum_squared += error * error;
        if let Some(width) = row.half_width {
            width_rows += 1;
            if error.abs() <= width {
                covered += 1;
            }
        }
    }
    let bias = sum_error / count;
    let mae = sum_abs / count;
    let rmse = (sum_squared / count).sqrt();
    let pass = options.tolerance.map(|t| rmse <= t).unwrap_or(true);
    let coverage = if width_rows > 0 {
        Some(covered as f64 / width_rows as f64)
    } else {
        None
    };
    let summary = format!(
        "{{\"kind\":\"{}\",\"sample_count\":{},\"bias\":{},\"mae\":{},\"rmse\":{},\"tolerance\":{},\"passed\":{},\"interval_rows\":{},\"interval_coverage\":{}}}\n",
        options.kind,
        rows.len(),
        bias,
        mae,
        rmse,
        options.tolerance.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
        pass,
        width_rows,
        coverage.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
    );
    (summary, pass)
}

fn run(options: &Options) -> Result<(String, bool), Box<dyn Error>> {
    let contents = std::fs::read_to_string(options.input.as_ref().expect("required"))?;
    let rows = parse(&contents).map_err(std::io::Error::other)?;
    Ok(summarize(options, &rows))
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.len() == 1 && matches!(args[0].as_str(), "--help" | "-h") {
        println!("{}", usage());
        return;
    }
    match parse_args(args).and_then(|options| run(&options).map_err(|error| error.to_string())) {
        Ok((summary, pass)) => {
            print!("{summary}");
            if !pass {
                std::process::exit(1);
            }
        }
        Err(error) => {
            eprintln!("lenslab-validate: {error}");
            std::process::exit(2);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reports_bias_rmse_and_coverage() {
        let rows = parse(
            "time_s,reference_value,predicted_value,half_width\n0,10,10.5,1\n1,20,19.5,1\n2,30,32,1\n",
        )
        .unwrap();
        assert_eq!(rows.len(), 3);
        let options = Options {
            kind: "scalar".into(),
            ..Options::default()
        };
        let (summary, pass) = summarize(&options, &rows);
        assert!(pass);
        assert!(
            summary.contains("\"interval_coverage\":0.6666666666666666"),
            "{summary}"
        );
        assert!(summary.contains("\"sample_count\":3"), "{summary}");
        let strict = Options {
            kind: "scalar".into(),
            tolerance: Some(0.5),
            ..Options::default()
        };
        assert!(!summarize(&strict, &rows).1);
    }

    #[test]
    fn rejects_bad_header_and_non_finite_values() {
        assert!(parse("a,b,c\n1,2,3\n").is_err());
        assert!(parse("time_s,reference_value,predicted_value\n0,nan,1\n").is_err());
    }
}
