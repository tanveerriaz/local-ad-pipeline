// Reads frames with Apple's Vision framework (built into macOS) and prints one JSON line per frame.
// Usage: frame_facts REFERENCE.png frame1.png frame2.png ...
// The reference is the still you approved; "match" is how far each frame has drifted from it.
import Foundation
import Vision
import CoreImage
import ImageIO

func load(_ p: String) -> CGImage? {
    guard let s = CGImageSourceCreateWithURL(URL(fileURLWithPath: p) as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(s, 0, nil)
}
func print_(_ o: [String: Any]) {
    if let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) { print(String(data: d, encoding: .utf8)!) }
}
func featurePrint(_ im: CGImage) -> VNFeaturePrintObservation? {
    let r = VNGenerateImageFeaturePrintRequest()
    try? VNImageRequestHandler(cgImage: im, options: [:]).perform([r])
    return r.results?.first as? VNFeaturePrintObservation
}
func box(_ b: CGRect) -> [Double] { [b.minX, 1 - b.maxY, b.width, b.height].map { (Double($0) * 1000).rounded() / 1000 } }

let args = Array(CommandLine.arguments.dropFirst())
guard args.count >= 1, let ref = load(args[0]) else { FileHandle.standardError.write("cannot read the reference\n".data(using: .utf8)!); exit(1) }
let refPrint = featurePrint(ref)
for p in args {
    guard let im = load(p) else { print_(["path": p, "error": "unreadable"]); continue }
    let faces = VNDetectFaceRectanglesRequest()
    let hands = VNDetectHumanHandPoseRequest(); hands.maximumHandCount = 6
    let people = VNDetectHumanRectanglesRequest(); people.upperBodyOnly = true
    let text = VNRecognizeTextRequest(); text.recognitionLevel = .accurate
    try? VNImageRequestHandler(cgImage: im, options: [:]).perform([faces, hands, people, text])
    var out: [String: Any] = ["path": p]
    out["faces"] = (faces.results ?? []).filter { $0.confidence > 0.6 }.map { box($0.boundingBox) }
    out["hands"] = (hands.results ?? []).filter { $0.confidence > 0.6 }.count
    out["people"] = (people.results ?? []).filter { $0.confidence > 0.6 }.map { box($0.boundingBox) }
    out["text"] = (text.results ?? []).compactMap { o -> String? in
        guard let c = o.topCandidates(1).first, c.confidence >= 0.5, c.string.count >= 3 else { return nil }
        return c.string
    }
    if let a = refPrint, let b = featurePrint(im) {
        var d: Float = 0
        if (try? a.computeDistance(&d, to: b)) != nil { out["match"] = Double(d) }
    }
    // how the whole picture has moved against the reference: scale 1 means no zoom
    let reg = VNHomographicImageRegistrationRequest(targetedCGImage: im, options: [:])
    try? VNImageRequestHandler(cgImage: ref, options: [:]).perform([reg])
    if let h = reg.results?.first as? VNImageHomographicAlignmentObservation {
        let m = h.warpTransform
        let a = m.columns.0.x, b = m.columns.1.x, c = m.columns.0.y, d = m.columns.1.y
        out["scale"] = Double(abs(a * d - b * c).squareRoot())
    }
    print_(out)
}
