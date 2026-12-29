// Run the shared Reader geometry functions on small, known EPSG:2039 shapes.
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const source=file=>fs.readFileSync(path.join(__dirname,"..",file),"utf8");
const reader=source("municipal_reader/site/reader.js");
const test={};
vm.runInNewContext(source("municipal_website/site/map-focus.js"),test);
vm.runInNewContext(reader.slice(reader.indexOf("  function objectPaths("),reader.indexOf("  function nearbyResults(")),test);
const square="POLYGON ((-10 -10,10 -10,10 10,-10 10,-10 -10))";
const hole="POLYGON ((-10 -10,10 -10,10 10,-10 10,-10 -10),(-2 -2,2 -2,2 2,-2 2,-2 -2))";
const next="POLYGON ((10 -3,15 -3,15 3,10 3,10 -3))";
const corner="POLYGON ((10 10,15 10,15 15,10 15,10 10))";
const footprint=(...wkts)=>({id:wkts[0],geometry:{crs:2039,type:"polygon",bounds:[-10,-10,15,15],wkts}});
const box=footprint(square),donut=footprint(hole);
const line={geometry:{crs:2039,type:"line",bounds:[-50,1,50,1],wkts:["LINESTRING (-50 1,50 1)"]}};
const point={geometry:{crs:2039,type:"point",bounds:[0,0,0,0]}};
const match=(o,relation,vertices,r=1)=>test.measure({x:0,y:0},o,r,test.MunicipalMapFocus,
  {relation,vertices,complete:true,pin:{area:box}});
assert.equal(match(box,"within"),undefined);
assert.equal(match(box,"contains").distance,0);
assert.equal(match(box,"within",null,16).inside,true);
assert.equal(match(donut,"contains"),undefined);
assert.equal(match(donut,"intersects"),undefined);
assert.equal(match(donut,"intersects",null,2).distance,2);
assert.equal(match(footprint(next,square),"contains").inside,true);
assert.equal(match(footprint("MULTIPOLYGON Z (((10 10 1,15 10 1,15 15 1,10 10 1)),((-1 -1 0,1 -1 2,1 1 0,-1 1 0,-1 -1 0)))"),"contains").inside,true);
assert.equal(match(line,"within"),undefined);
assert.equal(match(line,"intersects").distance,1);
assert.equal(match(line,"contains"),undefined);
assert.equal(match(footprint(next),"boundary").relation,"boundary");
assert.equal(match(footprint(corner),"boundary"),undefined);
assert.equal(match(box,"boundary"),undefined);
assert.equal(match(donut,"route",[[0,0],[1,1]]),undefined);
assert.equal(match(donut,"route",[[-20,0],[20,0]]).relation,"route");
assert.equal(match(point,"route",[[-1,1],[1,-1]]).relation,"route");
const outline=[[-1,-1],[-1,1],[1,1],[1,-1]];
assert.equal(match(point,"polygon",outline).relation,"polygon");
assert.equal(match(box,"polygon",outline).relation,"polygon");
assert.equal(match(donut,"polygon",outline),undefined);
const embedded=footprint(square);
embedded.rings=[[[[0,0,1],[1,0,2],[1,1,3],[0,0,1]]]];
assert.equal(match(embedded,"polygon",[[-2,-2],[3,-2],[3,3],[-2,3]]).relation,"polygon");
assert.equal(match(line,"polygon",outline).relation,"polygon");
assert.ok(test.validSketch(outline,true));
assert.ok(!test.validSketch([[0,0],[1,1],[0,1],[1,0]],true));
assert.ok(!test.validSketch([[0,0],[1,1],[2,2]],true));
assert.ok(!match({geometry:{crs:4326,type:"point",bounds:[0,0,0,0]}},"within"));
for(const path of [[[1,2],[1,2]],[[0,0],[Infinity,1]],Array.from({length:101},(_,i)=>[i,i])])
  assert.equal(test.validSketch(path,false),false);
assert.equal(test.validSketch([[0,0],[10,0],[10,10],[0,.01]],true),false);
assert.equal(test.measure({}, {geometry:footprint(next).geometry},0,test.MunicipalMapFocus,
  {relation:"boundary",pin:{area:{geometry:box.geometry}}}).relation,"boundary");
assert.equal(test.edgeRelation([0,0],[0,10],[.0000003,1],[.0000003,9]),2);
assert.equal(test.edgeRelation([0,0],[0,10],[.01,1],[.01,9]),0);
for(const wkt of [null,"POLYGON ((-10 -10,10 -10,10 10,-10 10))"])
  assert.equal(match(footprint(wkt),"contains"),undefined);
for(const bounds of [[0,0,2,2],[0,0,0,0,0],{}])
  assert.equal(match({geometry:{...point.geometry,bounds}},"within"),undefined);
assert.equal(test.measure({x:NaN,y:0},point,1,test.MunicipalMapFocus),undefined);
assert.equal(match(point,"intersects",null,NaN),undefined);
assert.equal(match(point,"polygon",[]),undefined);
const covered=(points,polygon=false,area=donut)=>test.coveredSketch(points,polygon,test.objectPaths(area),test.MunicipalMapFocus);
assert.equal(covered([[-5,5],[5,5]]),true);
assert.equal(covered([[-5,0],[5,0]]),false); // endpoints inside, crosses the hole
assert.equal(covered([[-5,2],[5,2]]),false); // touches the edge
assert.equal(covered([[-5,-5],[5,-5],[5,5],[-5,5]],true),false); // surrounds the hole
assert.equal(covered([[-5,-5],[5,-5],[5,5],[-5,5]],true,box),true);
assert.equal(covered([[-5,0],[5,0]],false,footprint("POLYGON ((-10 -10,10 -10,10 10,2 10,2 -3,-2 -3,-2 10,-10 10,-10 -10))")),false);
console.log("Spatial checks passed");
