// The homepage is a feed. Older decision workflows start from an explicit bookmark.
const home='http://127.0.0.1:'+Number(process.env.MUNICIPAL_READER_PORT||31982)+'/';
const record='intake-kz-daliyot-head-acceptance';
const example=home+'progress-timeline/?'+new URLSearchParams({
  research:'1',municipality:'municipality-katzrin',view:'records',scope:'record:'+record,event:'record-'+record,record
});
module.exports={home,example};
