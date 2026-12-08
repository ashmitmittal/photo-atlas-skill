import Foundation
import ImageIO
import AVFoundation

func num(_ v: Any?) -> Double? {
    if let d = v as? Double { return d }
    if let n = v as? NSNumber { return n.doubleValue }
    if let s = v as? String { return Double(s) }
    return nil
}

func emit(_ d: [String: Any]) {
    if let data = try? JSONSerialization.data(withJSONObject: d), let s = String(data: data, encoding: .utf8) {
        FileHandle.standardOutput.write((s + "\n").data(using: .utf8)!)
    }
}

func image(_ path: String) -> [String: Any] {
    var out: [String: Any] = ["path": path, "kind": "image"]
    guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
          let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [String: Any] else {
        out["error"] = "unreadable"; return out
    }
    let exif = props[kCGImagePropertyExifDictionary as String] as? [String: Any] ?? [:]
    let tiff = props[kCGImagePropertyTIFFDictionary as String] as? [String: Any] ?? [:]
    let gps = props[kCGImagePropertyGPSDictionary as String] as? [String: Any] ?? [:]
    if var lat = num(gps[kCGImagePropertyGPSLatitude as String]), var lon = num(gps[kCGImagePropertyGPSLongitude as String]) {
        if gps[kCGImagePropertyGPSLatitudeRef as String] as? String == "S" { lat = -lat }
        if gps[kCGImagePropertyGPSLongitudeRef as String] as? String == "W" { lon = -lon }
        out["lat"] = lat; out["lon"] = lon
        if let alt = num(gps[kCGImagePropertyGPSAltitude as String]) {
            out["alt"] = (gps[kCGImagePropertyGPSAltitudeRef as String] as? Int == 1) ? -alt : alt
        }
    }
    if let d = exif[kCGImagePropertyExifDateTimeOriginal as String] as? String ?? exif[kCGImagePropertyExifDateTimeDigitized as String] as? String ?? tiff[kCGImagePropertyTIFFDateTime as String] as? String {
        out["date"] = d
    }
    if let o = exif["OffsetTimeOriginal"] as? String ?? exif["OffsetTime"] as? String { out["offset"] = o }
    if let m = tiff[kCGImagePropertyTIFFMake as String] as? String { out["make"] = m }
    if let m = tiff[kCGImagePropertyTIFFModel as String] as? String { out["model"] = m }
    if let c = exif[kCGImagePropertyExifUserComment as String] as? String { out["comment"] = c }
    out["w"] = props[kCGImagePropertyPixelWidth as String] as? Int ?? 0
    out["h"] = props[kCGImagePropertyPixelHeight as String] as? Int ?? 0
    return out
}

func video(_ path: String) -> [String: Any] {
    var out: [String: Any] = ["path": path, "kind": "video"]
    let asset = AVURLAsset(url: URL(fileURLWithPath: path))
    for item in asset.metadata {
        let key = item.identifier?.rawValue ?? ""
        if key.hasSuffix("location.ISO6709"), let s = item.stringValue {
            let parts = s.replacingOccurrences(of: "/", with: "").split(whereSeparator: { $0 == "+" || $0 == "-" })
            var signs: [Double] = []
            for ch in s where ch == "+" || ch == "-" { signs.append(ch == "-" ? -1 : 1) }
            let vals = parts.compactMap { Double($0) }
            if vals.count >= 2, signs.count >= 2 {
                out["lat"] = vals[0] * signs[0]; out["lon"] = vals[1] * signs[1]
                if vals.count >= 3, signs.count >= 3 { out["alt"] = vals[2] * signs[2] }
            }
        } else if key.hasSuffix("creationdate"), let s = item.stringValue {
            out["iso"] = s
        } else if key.hasSuffix("model"), let s = item.stringValue {
            out["model"] = s
        } else if key.hasSuffix("make"), let s = item.stringValue {
            out["make"] = s
        }
    }
    return out
}

let videoExt: Set<String> = ["mov", "mp4", "m4v", "3gp"]
while let line = readLine() {
    let path = line.trimmingCharacters(in: .whitespaces)
    if path.isEmpty { continue }
    let ext = (path as NSString).pathExtension.lowercased()
    emit(videoExt.contains(ext) ? video(path) : image(path))
}
