// macOS transport only. Pairing messages are handled by the Meta SDK.
import Foundation
import CoreBluetooth
import Darwin

func emit(_ line:String) {
    FileHandle.standardOutput.write(Data((line+"\n").utf8))
}

final class Radio: NSObject, CBPeripheralManagerDelegate {
    let serviceID = CBUUID(string:"7fdd3d1c-38ea-46cf-8b46-314ecf5f240c")
    let rx = CBMutableCharacteristic(type:CBUUID(string:"4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01"),
        properties:[.write,.writeWithoutResponse],value:nil,permissions:.writeable)
    let tx = CBMutableCharacteristic(type:CBUUID(string:"d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c"),
        properties:[.read,.notify],value:nil,permissions:.readable)
    // Meta MGCommands status discovery. This device exposes no media or command plane.
    let statusService=CBMutableService(type:CBUUID(string:"65E6635D-174A-4AF0-805E-D1EDED7C2A63"),primary:true)
    let control=CBMutableCharacteristic(type:CBUUID(string:"732CE4AB-9F36-4F11-9147-0BAC4FCE97C4"),
        properties:[.notify,.writeWithoutResponse],value:nil,permissions:.writeable)
    let dataChannel=CBMutableCharacteristic(type:CBUUID(string:"5B84AFDF-3B31-4FEF-89E6-514A4A97ABB3"),
        properties:[.notify,.writeWithoutResponse],value:nil,permissions:.writeable)
    var statusPeer:CBCentral?
    var statusQueue:[Data]=[]
    var servicesReady=0
    var manager: CBPeripheralManager!
    var peer: CBCentral?
    var queue:[Data] = []
    var last=Data()
    func start() { manager=CBPeripheralManager(delegate:self, queue:.main) }
    func peripheralManagerDidUpdateState(_ peripheral:CBPeripheralManager) {
        switch peripheral.state {
        case .poweredOn:
            let service=CBMutableService(type:serviceID,primary:true)
            service.characteristics=[rx,tx]
            servicesReady=0
            statusService.characteristics=[control,dataChannel]
            peripheral.add(statusService)
            peripheral.add(service)
        case .unknown, .resetting: break
        default: emit("error Bluetooth unavailable");exit(2)
        }
    }
    func peripheralManager(_ m:CBPeripheralManager,didAdd service:CBService,error:Error?) {
        guard error == nil else {emit("error GATT");exit(2)}
        servicesReady+=1
        guard servicesReady==2 else {return}
        // macOS can truncate the discovery name if the UUID takes up the advertisement.
        m.startAdvertising([CBAdvertisementDataLocalNameKey:CommandLine.arguments[1]])
    }
    func peripheralManagerDidStartAdvertising(_ m:CBPeripheralManager,error:Error?) {
        if error != nil {emit("error advertising");exit(2)}
        emit("ready")
    }
    func peripheralManager(_ m:CBPeripheralManager,central:CBCentral,didSubscribeTo characteristic:CBCharacteristic) {
        if characteristic.uuid == control.uuid {statusPeer=central;emit("status subscribed");return}
        guard characteristic.uuid == tx.uuid else {return}
        guard peer == nil || peer?.identifier == central.identifier else {return}
        peer=central
        emit("mtu \(central.maximumUpdateValueLength + 3)")
        flush()
    }
    func peripheralManager(_ m:CBPeripheralManager,central:CBCentral,didUnsubscribeFrom characteristic:CBCharacteristic) {
        if characteristic.uuid == control.uuid {statusPeer=nil;statusQueue.removeAll()}
        if characteristic.uuid == tx.uuid && peer?.identifier == central.identifier {reset()}
    }
    func reset() {peer=nil;queue.removeAll();last=Data();emit("reset")}
    func peripheralManager(_ m:CBPeripheralManager,didReceiveWrite requests:[CBATTRequest]) {
        guard let first=requests.first else {return}
        emit("status write-batch " + String(requests.count))
        if first.characteristic.uuid == control.uuid {
            guard first.central.identifier == statusPeer?.identifier, statusQueue.count < 32 else {
                emit("status rejected-write");m.respond(to:first,withResult:.writeNotPermitted);return
            }
            for request in requests {
                guard let cmd=request.value?.first else {continue}
                if cmd == 10 {statusQueue += [Data([8,0]),Data([16,10])]}
                else {statusQueue.append(Data([25,cmd,1,1,0]))}
            }
            m.respond(to:first,withResult:.success)
            emit("status requested")
            flush()
            return
        }
        guard requests.allSatisfy({$0.characteristic.uuid == rx.uuid && $0.value != nil &&
            (peer?.identifier == $0.central.identifier)}) else {
            emit("status rejected-write");m.respond(to:first,withResult:.writeNotPermitted);return
        }
        m.respond(to:first,withResult:.success)
        for req in requests {emit("rx "+req.value!.base64EncodedString())}
    }
    func peripheralManager(_ m:CBPeripheralManager,didReceiveRead req:CBATTRequest) {
        guard req.central.identifier == peer?.identifier,req.offset <= last.count else {
            m.respond(to:req,withResult:.readNotPermitted);return
        }
        req.value=last.subdata(in:req.offset..<last.count)
        m.respond(to:req,withResult:.success)
    }
    func peripheralManagerIsReady(toUpdateSubscribers m:CBPeripheralManager) {flush()}
    func flush() {
        if let receiver=statusPeer {
            while let packet=statusQueue.first,manager.updateValue(packet,for:control,onSubscribedCentrals:[receiver]) {
                statusQueue.removeFirst()
            }
        }
        guard let peer=peer else {return}
        while let packet=queue.first,manager.updateValue(packet,for:tx,onSubscribedCentrals:[peer]) {
            last=packet;queue.removeFirst();emit("status queued-notification")
        }
    }
    func receive(_ line:String) {
        if line=="reset" {reset()}
        else if let packet=Data(base64Encoded:line) {queue.append(packet);flush()}
    }
}
let radio=Radio()
radio.start()
DispatchQueue.global().async {
    while let input=readLine() {DispatchQueue.main.async {radio.receive(input)}}
    DispatchQueue.main.async {exit(0)}
}
dispatchMain()
