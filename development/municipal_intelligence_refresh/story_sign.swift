// Dedicated Katzrin batch key. The original person-present operator key is never opened.
import CryptoKit
import LocalAuthentication
import Security
import Foundation
import Darwin

umask(0o077)
let files = FileManager.default
let home = files.homeDirectoryForCurrentUser.appendingPathComponent(".codex/municipal-research/updates")
let publicKey = home.appendingPathComponent("approver.pem")
let handle = home.appendingPathComponent("device.blob")
let policy = home.appendingPathComponent("standing.json")
typealias Key = SecureEnclave.P256.Signing.PrivateKey
enum Failure: Error { case invalid, unavailable, denied }
func hash(_ bytes:Data) -> String {
    SHA256.hash(data:bytes).map { String(format:"%02x", $0) }.joined()
}
func exists(_ path:URL) -> Bool { files.fileExists(atPath:path.path) }
func read(_ path:URL) throws -> Data {
    let a = try files.attributesOfItem(atPath:path.path)
    guard path.resolvingSymlinksInPath().path == path.path,
          (a[.type] as? FileAttributeType) == .typeRegular,
          (a[.ownerAccountID] as? NSNumber)?.uint32Value == getuid(),
          let mode = a[.posixPermissions] as? NSNumber, mode.intValue & 0o077 == 0 else { throw Failure.denied }
    return try Data(contentsOf:path)
}
func run() throws {
    let args = Array(CommandLine.arguments.dropFirst())
    let context = LAContext()
    context.interactionNotAllowed = true
    guard SecureEnclave.isAvailable, home.resolvingSymlinksInPath().path == home.path else { throw Failure.unavailable }
    if args == ["enroll"] {
        guard !exists(handle), !exists(publicKey), !exists(policy),
              let control = SecAccessControlCreateWithFlags(nil,kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
                                                           [.privateKeyUsage],nil) else { throw Failure.denied }
        let fresh = try Key(accessControl:control,authenticationContext:context)
        try fresh.dataRepresentation.write(to:handle,options:.withoutOverwriting)
        try Data((fresh.publicKey.pemRepresentation+"\n").utf8).write(to:publicKey,options:.withoutOverwriting)
    }
    let key = try Key(dataRepresentation:read(handle),authenticationContext:context)
    guard try read(publicKey) == Data((key.publicKey.pemRepresentation+"\n").utf8) else {throw Failure.invalid}
    if args == ["check"] || args == ["enroll"] {
        let sample = Data(("Katzrin local signing test "+UUID().uuidString).utf8)
        guard try key.publicKey.isValidSignature(key.signature(for:sample),for:sample) else {throw Failure.invalid}
        print("Device key check passed without interaction")
        return
    }
    guard args.count == 3, ["sign","sign-once"].contains(args[0]),
          args[1].range(of:"^[a-f0-9]{64}$",options:.regularExpression) != nil else {throw Failure.invalid}
    let job = args[1]
    let src = home.appendingPathComponent(job+".json")
    let dst = home.appendingPathComponent(job+".sig")
    let revoked = home.appendingPathComponent(job+".revoked")
    let raw = try read(src)
    let standing = try read(policy)
    let once = args[0] == "sign-once"
    let selected = once ? home.appendingPathComponent("once-"+job+".json") : policy
    let settings = try read(selected)
    let now = Date().timeIntervalSince1970
    guard raw.count <= 32000, hash(raw)==args[2], !exists(dst), !exists(revoked),
          let cfg = try JSONSerialization.jsonObject(with:settings) as? [String:Any],
          cfg["public_key"] as? String == hash(try read(publicKey)),
          let spec = try JSONSerialization.jsonObject(with:raw) as? [String:Any],
          let scope = spec["binding"] as? [String:Any],
          scope["job"] as? String == job, scope["city"] as? Int == 4100,
          scope["phase"] as? String == "discovery", scope["mode"] as? String == "A",
          scope["purpose"] as? String == "Private Katzrin story study",
          scope["objective"] as? String == "Katzrin private incremental updates and independent original-page checks. No admission or publication.",
          let profile = cfg["registration"] as? String, scope["story_profile"] as? String == profile,
          scope["registration"] as? String == profile,
          let model = spec["profile"] as? [String:Any], let limits = scope["limits"] as? [String:Any],
          let docs = limits["documents"] as? Int, (1...20).contains(docs),
          let turns = limits["turns"] as? Int, (1...124).contains(turns),
          let tokens = limits["tokens"] as? Int, (1...900000).contains(tokens),
          let seconds = limits["seconds"] as? Int, (1...10800).contains(seconds),
          let issued = spec["issued"] as? Double, let expires = spec["expires"] as? Double,
          issued <= now, now < expires, expires-issued <= Double(seconds+7200),
          let workspace = scope["workspace"] as? String,
          workspace.hasPrefix(files.homeDirectoryForCurrentUser.path+"/Desktop/projects/DocSegmantation/runs/website-updates/"),
          workspace.hasSuffix("/case"), URL(fileURLWithPath:workspace).resolvingSymlinksInPath().path == workspace
          else { throw Failure.denied }
    if scope["resident_model"] != nil {
        let editorial = ["model":"gpt-6.3-astra", "effort":"medium"]
        let desk = URL(fileURLWithPath:workspace).appendingPathComponent("desk.json")
        guard scope["resident_model"] as? [String:String] == editorial,
              model["model"] as? String == editorial["model"], model["effort"] as? String == editorial["effort"],
              let input = try JSONSerialization.jsonObject(with:read(desk)) as? [String:Any],
              let resident = input["resident_updates"] as? [String:Any],
              resident["code"] as? Int == 4100 else { throw Failure.denied }
    } else {
        guard model["model"] as? String == "gpt-6.2-sol", model["effort"] as? String == "low"
              else { throw Failure.denied }
    }
    if once {
        let registered = home.deletingLastPathComponent().appendingPathComponent("profile.json")
        guard cfg["job"] as? String == job, cfg["permit"] as? String == hash(raw),
              cfg["standing"] as? String == hash(standing), cfg["workspace"] as? String == workspace,
              hash(try read(registered)) == profile,
              let base = try JSONSerialization.jsonObject(with:standing) as? [String:Any],
              base["public_key"] as? String == hash(try read(publicKey)),
              let primary = base["registration"] as? String, primary != profile
              else { throw Failure.denied }
    }
    let signature = try key.signature(for:raw)
    guard raw == (try read(src)), settings == (try read(selected)), standing == (try read(policy)), !exists(revoked),
          key.publicKey.isValidSignature(signature,for:raw) else { throw Failure.invalid }
    try signature.derRepresentation.write(to:dst,options:.withoutOverwriting)
    print("Signed private Katzrin job",job)
}
do { try run() } catch { print("Noninteractive signing unavailable",error); exit(1) }
